from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.db import get_db
from app.models import DubSession, DubTake, User
from app.problems import problem_responses
from app.services.deletion import StorageUnavailableError, delete_keys_idempotent

router = APIRouter(prefix="/api/dub-sessions", tags=["dub-sessions"])


@router.delete(
    "/{session_id}",
    status_code=204,
    responses=problem_responses(401, 403, 404, 409, 422, 503),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def delete_dub_session(
    session_id: UUID,
    request: Request,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
):
    try:
        dub = session.scalar(
            select(DubSession)
            .where(DubSession.id == session_id, DubSession.user_id == user.id)
            .with_for_update()
        )
        if dub is None:
            session.rollback()
            raise HTTPException(status_code=404, detail="Dub session not found.")
        if dub.status == "rendering":
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="A rendering dub session cannot be deleted.",
            )
        keys = [dub.result_video_key]
        keys.extend(
            session.scalars(
                select(DubTake.audio_key).where(DubTake.session_id == session_id)
            ).all()
        )
        dub.is_deleting = True
        session.commit()
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to begin dub deletion right now."
        ) from error

    try:
        delete_keys_idempotent(request.app.state.storage, keys)
    except StorageUnavailableError as error:
        raise HTTPException(
            status_code=503, detail="Storage service is unavailable."
        ) from error

    try:
        session.execute(
            delete(DubSession).where(
                DubSession.id == session_id,
                DubSession.user_id == user.id,
            )
        )
        session.commit()
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to complete dub deletion right now."
        ) from error
    return Response(status_code=204)
