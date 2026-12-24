import math
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.db import get_db
from app.models import Clip, Complaint, DubSession, User
from app.problems import problem_responses
from app.schemas.complaints import ComplaintCreateRequest, ComplaintReceipt

router = APIRouter(prefix="/api/complaints", tags=["complaints"])

COMPLAINT_HOURLY_LIMIT = 10


def _receipt(complaint: Complaint) -> ComplaintReceipt:
    return ComplaintReceipt(
        id=complaint.id,
        target_type=complaint.target_type,
        target_id=complaint.target_id,
        category=complaint.category,
        comment=complaint.comment,
        created_at=complaint.created_at,
    )


def _target_not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Complaint target not found.")


def _visible_target_owner_id(session: Session, payload: ComplaintCreateRequest):
    if payload.target_type == "clip":
        return session.scalar(
            select(Clip.author_id).where(
                Clip.id == payload.target_id,
                Clip.is_public.is_(True),
                Clip.status == "ready",
                Clip.is_hidden.is_(False),
                Clip.is_deleting.is_(False),
            )
        )
    return session.scalar(
        select(DubSession.user_id)
        .join(Clip, Clip.id == DubSession.clip_id)
        .where(
            DubSession.id == payload.target_id,
            DubSession.is_public.is_(True),
            DubSession.status == "ready",
            DubSession.is_hidden.is_(False),
            DubSession.is_deleting.is_(False),
            Clip.is_public.is_(True),
            Clip.status == "ready",
            Clip.is_hidden.is_(False),
            Clip.is_deleting.is_(False),
        )
    )


@router.post(
    "",
    response_model=ComplaintReceipt,
    status_code=201,
    responses={
        200: {
            "description": "An existing open complaint for this target is returned.",
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/ComplaintReceipt"}
                }
            },
        },
        **problem_responses(401, 403, 404, 422, 429),
        429: {
            **problem_responses(429)[429],
            "headers": {
                "Retry-After": {
                    "description": "Seconds until another new complaint is accepted.",
                    "schema": {"type": "integer"},
                }
            },
        },
    },
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def create_complaint(
    payload: ComplaintCreateRequest,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
):
    try:
        session.execute(select(User.id).where(User.id == user.id).with_for_update())
        target_owner_id = _visible_target_owner_id(session, payload)
        if target_owner_id is None:
            session.rollback()
            raise _target_not_found()
        if target_owner_id == user.id:
            session.rollback()
            raise HTTPException(
                status_code=403, detail="You cannot report your own content."
            )

        existing = session.scalar(
            select(Complaint).where(
                Complaint.reporter_id == user.id,
                Complaint.target_type == payload.target_type,
                Complaint.target_id == payload.target_id,
                Complaint.status == "open",
            )
        )
        if existing is not None:
            receipt = _receipt(existing)
            session.rollback()
            response.status_code = 200
            return receipt

        now = datetime.now(UTC)
        window_start = now - timedelta(hours=1)
        recent_count = session.scalar(
            select(func.count())
            .select_from(Complaint)
            .where(
                Complaint.reporter_id == user.id,
                Complaint.created_at >= window_start,
            )
        )
        if (recent_count or 0) >= COMPLAINT_HOURLY_LIMIT:
            oldest = session.scalar(
                select(func.min(Complaint.created_at)).where(
                    Complaint.reporter_id == user.id,
                    Complaint.created_at >= window_start,
                )
            )
            retry_after = (
                max(
                    1,
                    int(
                        math.ceil(
                            (
                                oldest
                                + timedelta(hours=1)
                                - datetime.now(UTC)
                            ).total_seconds()
                        )
                    ),
                )
                if oldest is not None
                else 3600
            )
            session.rollback()
            raise HTTPException(
                status_code=429,
                detail="Too many new complaints. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )

        complaint = Complaint(
            reporter_id=user.id,
            target_type=payload.target_type,
            target_id=payload.target_id,
            category=payload.category,
            comment=payload.comment,
            status="open",
        )
        session.add(complaint)
        session.flush()
        session.refresh(complaint)
        receipt = _receipt(complaint)
        session.commit()
        return receipt
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to submit complaint right now."
        ) from error
