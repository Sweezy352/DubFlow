from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.auth import get_current_admin
from app.db import get_db
from app.models import AdminAuditLog, Clip, Complaint, DubSession, User
from app.problems import problem_responses
from app.schemas.complaints import (
    AdminComplaintListResponse,
    AdminComplaintResponse,
    ComplaintCloseRequest,
    ModerationRequest,
    ModerationResponse,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _complaint_response(complaint: Complaint) -> AdminComplaintResponse:
    return AdminComplaintResponse(
        id=complaint.id,
        reporter_id=complaint.reporter_id,
        target_type=complaint.target_type,
        target_id=complaint.target_id,
        category=complaint.category,
        comment=complaint.comment,
        status=complaint.status,
        created_at=complaint.created_at,
        closed_at=complaint.closed_at,
        closed_by_admin_id=complaint.closed_by_admin_id,
    )


@router.get(
    "/complaints",
    response_model=AdminComplaintListResponse,
    responses=problem_responses(401, 403, 422),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def list_admin_complaints(
    session: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(get_current_admin)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    total = session.scalar(select(func.count()).select_from(Complaint)) or 0
    complaints = session.scalars(
        select(Complaint)
        .order_by(Complaint.created_at.desc(), Complaint.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return AdminComplaintListResponse(
        items=[_complaint_response(complaint) for complaint in complaints],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/complaints/{complaint_id}",
    response_model=AdminComplaintResponse,
    responses=problem_responses(401, 403, 404, 422),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def get_admin_complaint(
    complaint_id: UUID,
    session: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(get_current_admin)],
):
    complaint = session.get(Complaint, complaint_id)
    if complaint is None:
        raise HTTPException(status_code=404, detail="Complaint not found.")
    return _complaint_response(complaint)


@router.post(
    "/complaints/{complaint_id}/close",
    response_model=AdminComplaintResponse,
    responses=problem_responses(401, 403, 404, 409, 422, 503),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def close_admin_complaint(
    complaint_id: UUID,
    payload: ComplaintCloseRequest,
    session: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    try:
        complaint = session.scalar(
            select(Complaint).where(Complaint.id == complaint_id).with_for_update()
        )
        if complaint is None:
            session.rollback()
            raise HTTPException(status_code=404, detail="Complaint not found.")
        if complaint.status != "open":
            session.rollback()
            raise HTTPException(status_code=409, detail="Complaint is already closed.")
        old_status = complaint.status
        now = datetime.now(UTC)
        complaint.status = payload.status
        complaint.closed_at = now
        complaint.closed_by_admin_id = admin.id
        session.add(
            AdminAuditLog(
                admin_id=admin.id,
                action="close_complaint",
                target_type="complaint",
                target_id=complaint.id,
                reason=payload.reason,
                old_value=old_status,
                new_value=payload.status,
            )
        )
        session.commit()
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to close complaint right now."
        ) from error
    return _complaint_response(complaint)


@router.put(
    "/moderation/{target_type}/{target_id}",
    response_model=ModerationResponse,
    responses=problem_responses(401, 403, 404, 422, 503),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def moderate_target(
    target_type: Literal["clip", "dub_session"],
    target_id: UUID,
    payload: ModerationRequest,
    session: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(get_current_admin)],
):
    model = Clip if target_type == "clip" else DubSession
    try:
        target = session.scalar(
            select(model).where(model.id == target_id).with_for_update()
        )
        if target is None:
            session.rollback()
            raise HTTPException(status_code=404, detail="Moderation target not found.")
        old_hidden = target.is_hidden
        if old_hidden != payload.is_hidden:
            target.is_hidden = payload.is_hidden
            session.add(
                AdminAuditLog(
                    admin_id=admin.id,
                    action="hide" if payload.is_hidden else "unhide",
                    target_type=target_type,
                    target_id=target_id,
                    reason=payload.reason,
                    old_value=old_hidden,
                    new_value=payload.is_hidden,
                )
            )
            session.commit()
        else:
            session.commit()
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to moderate content right now."
        ) from error
    return ModerationResponse(
        target_type=target_type,
        target_id=target_id,
        is_hidden=payload.is_hidden,
    )
