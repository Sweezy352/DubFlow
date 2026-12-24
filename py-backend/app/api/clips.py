from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.auth import get_optional_user
from app.db import get_db
from app.models import Clip, User
from app.problems import problem_responses
from app.schemas.auth import ClipStatusResponse

router = APIRouter(prefix="/api/clips", tags=["clips"])


@router.get(
    "/{clip_id}",
    response_model=ClipStatusResponse,
    responses=problem_responses(401, 404, 422),
    openapi_extra={"security": [{"accessTokenCookie": []}, {}]},
)
def get_clip(
    clip_id: UUID,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User | None, Depends(get_optional_user)],
):
    visibility = Clip.is_public.is_(True) & (Clip.status == "ready")
    if user is not None:
        visibility = or_(visibility, Clip.author_id == user.id)
    clip = session.scalar(select(Clip).where(Clip.id == clip_id, visibility))
    if clip is None:
        raise HTTPException(status_code=404, detail="Clip not found.")
    return ClipStatusResponse(
        id=clip.id,
        title=clip.title,
        status=clip.status,
        duration_ms=clip.duration_ms,
        error_message=clip.error_message,
    )
