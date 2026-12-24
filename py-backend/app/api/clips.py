import math
import os
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from botocore.exceptions import ClientError
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.orm import Session

from app.api.auth import get_current_user, get_optional_user
from app.db import get_db
from app.models import Clip, ClipUploadReservation, DubSession, DubTake, User
from app.problems import problem_responses
from app.schemas.auth import ClipStatusResponse
from app.schemas.clips import (
    MULTIPART_PART_SIZE_BYTES,
    MULTIPART_THRESHOLD_BYTES,
    UPLOAD_URL_EXPIRES_IN_SECONDS,
    ClipDeleteResponse,
    ClipDetailResponse,
    ClipLibraryResponse,
    ClipPublicationRequest,
    ClipPublicationResponse,
    ClipSummary,
    CompleteClipRequest,
    DedupSuggestion,
    MultipartPartUrl,
    MultipartUploadInfo,
    PublicDubSummary,
    SingleUploadInfo,
    UploadUrlRequest,
    UploadUrlResponse,
)
from app.services.deletion import StorageUnavailableError, delete_keys_idempotent
from app.workers import tasks as worker_tasks

router = APIRouter(prefix="/api/clips", tags=["clips"])

DAILY_UPLOAD_RESERVATION_LIMIT = 10
GET_URL_EXPIRES_IN_SECONDS = 3600
_RETRY_AFTER_RESPONSE = {
    "Retry-After": {
        "description": "Seconds until the next UTC day when upload quota resets.",
        "schema": {"type": "integer"},
    }
}
_JSON_RESPONSE_SCHEMA = {
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/UploadUrlResponse"}}}
}


def _clip_response(clip: Clip) -> ClipStatusResponse:
    return ClipStatusResponse(
        id=clip.id,
        title=clip.title,
        status=clip.status,
        duration_ms=clip.duration_ms,
        error_message=clip.error_message,
    )


def _utc_day_bounds() -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return start, start + timedelta(days=1)


def _presigned_get_url(storage, key: str | None) -> str | None:
    if not key:
        return None
    try:
        return storage.presigned_get(key, expires_in=GET_URL_EXPIRES_IN_SECONDS)
    except Exception as error:
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error


def _commit_or_503(session: Session, detail: str = "Unable to save changes right now.") -> None:
    try:
        session.commit()
    except Exception as error:
        session.rollback()
        raise HTTPException(status_code=503, detail=detail) from error


def _upload_reservations_today(
    session: Session, user_id: UUID, day_start: datetime, next_day: datetime
) -> int:
    reserved_today = session.scalar(
        select(func.count())
        .select_from(ClipUploadReservation)
        .where(
            ClipUploadReservation.user_id == user_id,
            ClipUploadReservation.created_at >= day_start,
            ClipUploadReservation.created_at < next_day,
        )
    )
    has_reservation = exists(
        select(ClipUploadReservation.id).where(ClipUploadReservation.clip_id == Clip.id)
    )
    legacy_today = session.scalar(
        select(func.count())
        .select_from(Clip)
        .where(
            Clip.author_id == user_id,
            Clip.created_at >= day_start,
            Clip.created_at < next_day,
            ~has_reservation,
        )
    )
    return (reserved_today or 0) + (legacy_today or 0)


def _find_visible_ready_clip(session: Session, user: User, sha256: str) -> Clip | None:
    visibility = or_(Clip.author_id == user.id, Clip.is_public.is_(True))
    return session.scalar(
        select(Clip)
        .where(
            Clip.sha256 == sha256,
            Clip.status == "ready",
            Clip.is_hidden.is_(False),
            Clip.is_deleting.is_(False),
            visibility,
        )
        .order_by(Clip.created_at.desc(), Clip.id.desc())
        .limit(1)
    )


def _is_missing_object(error: ClientError) -> bool:
    code = str(error.response.get("Error", {}).get("Code", ""))
    status = int(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0))
    return code in {"404", "NoSuchKey", "NotFound"} or status == 404


def _head_object(storage, key: str):
    try:
        return storage.head_object(key)
    except ClientError as error:
        if _is_missing_object(error):
            return None
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error
    except Exception as error:
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error


def _delete_object(storage, key: str) -> None:
    try:
        storage.delete_object(key)
    except Exception as error:
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error


def _validate_upload_metadata(storage, clip: Clip, metadata: dict) -> None:
    actual_size = metadata.get("ContentLength")
    actual_type = str(metadata.get("ContentType", "")).split(";")[0].strip().lower()
    if actual_size != clip.source_size_bytes or actual_type != clip.source_content_type:
        _delete_object(storage, clip.source_key)
        raise HTTPException(
            status_code=409,
            detail="Uploaded object does not match the requested metadata.",
        )


def _validate_uploaded_object(storage, clip: Clip) -> None:
    metadata = _head_object(storage, clip.source_key)
    if metadata is None:
        raise HTTPException(status_code=409, detail="Uploaded object was not found.")
    _validate_upload_metadata(storage, clip, metadata)


def _validate_multipart_payload(
    clip: Clip, payload: CompleteClipRequest | None
) -> tuple[str, list[dict]]:
    if payload is None or payload.upload_id is None or payload.parts is None:
        raise HTTPException(
            status_code=422,
            detail="Multipart upload confirmation requires upload_id and ordered parts.",
        )
    expected_part_count = math.ceil(clip.source_size_bytes / MULTIPART_PART_SIZE_BYTES)
    if [part.part_number for part in payload.parts] != list(range(1, expected_part_count + 1)):
        raise HTTPException(
            status_code=422,
            detail="Parts must contain every expected part number in ascending order.",
        )
    parts = [{"PartNumber": part.part_number, "ETag": part.etag} for part in payload.parts]
    return payload.upload_id, parts


def _complete_multipart(storage, clip: Clip, payload: CompleteClipRequest) -> None:
    upload_id, parts = _validate_multipart_payload(clip, payload)
    try:
        storage.complete_multipart_upload(clip.source_key, upload_id, parts)
    except ClientError as error:
        code = str(error.response.get("Error", {}).get("Code", ""))
        if code == "NoSuchUpload":
            metadata = _head_object(storage, clip.source_key)
            if metadata is None:
                raise HTTPException(
                    status_code=409,
                    detail="Multipart upload is invalid or expired.",
                ) from error
            _validate_upload_metadata(storage, clip, metadata)
            return
        if (
            code
            in {
                "InvalidPart",
                "InvalidPartOrder",
                "EntityTooSmall",
                "MalformedXML",
            }
            or 400 <= int(error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)) < 500
        ):
            raise HTTPException(
                status_code=409,
                detail="Multipart upload could not be completed with the supplied parts.",
            ) from error
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error
    except Exception as error:
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error
    _validate_uploaded_object(storage, clip)


@router.post(
    "/upload-url",
    response_model=UploadUrlResponse,
    status_code=201,
    responses={
        200: {
            "description": (
                "A visible ready clip with the same hash is suggested; "
                "no upload reservation is created."
            ),
            **_JSON_RESPONSE_SCHEMA,
        },
        **problem_responses(401, 403, 422, 429, 503),
        429: {
            **problem_responses(429)[429],
            "headers": _RETRY_AFTER_RESPONSE,
        },
    },
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def upload_url(
    payload: UploadUrlRequest,
    request: Request,
    response: Response,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
):
    suggestion_clip = _find_visible_ready_clip(session, user, payload.sha256)
    suggestion = (
        DedupSuggestion(
            id=suggestion_clip.id,
            title=suggestion_clip.title,
            status="ready",
        )
        if suggestion_clip is not None
        else None
    )
    if suggestion is not None and not payload.force_upload:
        response.status_code = 200
        return UploadUrlResponse(clip=None, upload=None, dedup_suggestion=suggestion)

    try:
        session.execute(select(User.id).where(User.id == user.id).with_for_update())
        day_start, next_day = _utc_day_bounds()
        reservations_today = _upload_reservations_today(
            session, user.id, day_start, next_day
        )
        if reservations_today >= DAILY_UPLOAD_RESERVATION_LIMIT:
            retry_after = max(1, int((next_day - datetime.now(UTC)).total_seconds()))
            session.rollback()
            raise HTTPException(
                status_code=429,
                detail="Daily upload reservation quota exceeded.",
                headers={"Retry-After": str(retry_after)},
            )

        clip_id = uuid4()
        extension = os.path.splitext(payload.filename)[1].lower().lstrip(".")
        source_key = f"raw/clips/{clip_id}/{uuid4()}.{extension}"
        clip = Clip(
            id=clip_id,
            author_id=user.id,
            title=payload.title,
            source_type=payload.source_type,
            original_lang=payload.original_lang,
            target_lang=payload.target_lang,
            status="uploading",
            is_public=payload.is_public,
            source_key=source_key,
            source_content_type=payload.content_type,
            source_size_bytes=payload.file_size,
        )
        session.add(clip)
        session.flush()
        session.add(ClipUploadReservation(user_id=user.id, clip_id=clip_id))
        storage = request.app.state.storage
        multipart_upload_id = None
        try:
            if payload.file_size <= MULTIPART_THRESHOLD_BYTES:
                url = storage.presigned_put(
                    source_key,
                    payload.content_type,
                    expires_in=UPLOAD_URL_EXPIRES_IN_SECONDS,
                )
                upload_info = SingleUploadInfo(
                    kind="single",
                    url=url,
                    content_type=payload.content_type,
                    expires_in=UPLOAD_URL_EXPIRES_IN_SECONDS,
                )
            else:
                multipart_upload_id = storage.create_multipart_upload(
                    source_key, payload.content_type
                )
                part_count = math.ceil(payload.file_size / MULTIPART_PART_SIZE_BYTES)
                parts = [
                    MultipartPartUrl(
                        part_number=part_number,
                        url=storage.presigned_upload_part(
                            source_key,
                            multipart_upload_id,
                            part_number,
                            expires_in=UPLOAD_URL_EXPIRES_IN_SECONDS,
                        ),
                    )
                    for part_number in range(1, part_count + 1)
                ]
                upload_info = MultipartUploadInfo(
                    kind="multipart",
                    upload_id=multipart_upload_id,
                    content_type=payload.content_type,
                    part_size=MULTIPART_PART_SIZE_BYTES,
                    part_count=part_count,
                    parts=parts,
                    expires_in=UPLOAD_URL_EXPIRES_IN_SECONDS,
                )
            clip_response = _clip_response(clip)
            session.commit()
        except Exception as error:
            session.rollback()
            if multipart_upload_id is not None:
                try:
                    storage.abort_multipart_upload(source_key, multipart_upload_id)
                except Exception:
                    pass
            if isinstance(error, HTTPException):
                raise
            raise HTTPException(
                status_code=503, detail="Storage service is unavailable."
            ) from error
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error

    response.status_code = 201
    return UploadUrlResponse(
        clip=clip_response,
        upload=upload_info,
        dedup_suggestion=suggestion,
    )


@router.post(
    "/{clip_id}/complete",
    response_model=ClipStatusResponse,
    responses=problem_responses(401, 403, 404, 409, 422, 503),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def complete_clip(
    clip_id: UUID,
    request: Request,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
    payload: Annotated[CompleteClipRequest | None, Body()] = None,
):
    clip = session.scalar(
        select(Clip).where(Clip.id == clip_id, Clip.author_id == user.id).with_for_update()
    )
    if clip is None:
        session.rollback()
        raise HTTPException(status_code=404, detail="Clip not found.")
    if clip.status != "uploading":
        response = _clip_response(clip)
        session.rollback()
        return response
    if clip.source_size_bytes is None or clip.source_content_type is None:
        session.rollback()
        raise HTTPException(status_code=409, detail="Clip upload metadata is incomplete.")

    try:
        storage = request.app.state.storage
        is_multipart = clip.source_size_bytes > MULTIPART_THRESHOLD_BYTES
        if is_multipart:
            if payload is None:
                raise HTTPException(
                    status_code=422,
                    detail=("Multipart upload confirmation requires upload_id and ordered parts."),
                )
            _complete_multipart(storage, clip, payload)
        else:
            if payload is not None and (payload.upload_id is not None or payload.parts is not None):
                raise HTTPException(
                    status_code=422,
                    detail="Single uploads do not accept multipart confirmation fields.",
                )
            _validate_uploaded_object(storage, clip)

        clip.status = "processing"
        session.flush()
        try:
            worker_tasks.enqueue_clip_processing(str(clip.id))
        except Exception as error:
            session.rollback()
            raise HTTPException(
                status_code=503, detail="Processing queue is unavailable."
            ) from error
        response = _clip_response(clip)
        try:
            session.commit()
        except Exception as error:
            session.rollback()
            raise HTTPException(
                status_code=503, detail="Unable to confirm upload right now."
            ) from error
        return response
    except HTTPException:
        session.rollback()
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(status_code=503, detail="Storage service is unavailable.") from error


@router.get(
    "",
    response_model=ClipLibraryResponse,
    responses=problem_responses(422),
    openapi_extra={"security": [{"accessTokenCookie": []}, {}]},
)
def list_clips(
    session: Annotated[Session, Depends(get_db)],
    source_type: Literal["anime", "movie", "game"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    visibility = [
        Clip.is_public.is_(True),
        Clip.status == "ready",
        Clip.is_hidden.is_(False),
        Clip.is_deleting.is_(False),
    ]
    if source_type is not None:
        visibility.append(Clip.source_type == source_type)
    total = session.scalar(select(func.count()).select_from(Clip).where(*visibility)) or 0
    clips = session.scalars(
        select(Clip)
        .where(*visibility)
        .order_by(Clip.created_at.desc(), Clip.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return ClipLibraryResponse(
        items=[
            ClipSummary(
                id=clip.id,
                title=clip.title,
                source_type=clip.source_type,
                original_lang=clip.original_lang,
                target_lang=clip.target_lang,
                duration_ms=clip.duration_ms,
                created_at=clip.created_at,
            )
            for clip in clips
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.put(
    "/{clip_id}/publication",
    response_model=ClipPublicationResponse,
    responses=problem_responses(401, 403, 404, 422),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def set_clip_publication(
    clip_id: UUID,
    payload: ClipPublicationRequest,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
):
    clip = session.scalar(
        select(Clip)
        .where(
            Clip.id == clip_id,
            Clip.author_id == user.id,
            Clip.is_deleting.is_(False),
        )
        .with_for_update()
    )
    if clip is None:
        session.rollback()
        raise HTTPException(status_code=404, detail="Clip not found.")
    clip.is_public = payload.is_public
    _commit_or_503(session)
    return ClipPublicationResponse(id=clip.id, is_public=clip.is_public)


@router.get(
    "/{clip_id}/details",
    response_model=ClipDetailResponse,
    responses=problem_responses(401, 404, 422, 503),
    openapi_extra={"security": [{"accessTokenCookie": []}, {}]},
)
def get_clip_details(
    clip_id: UUID,
    request: Request,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User | None, Depends(get_optional_user)],
):
    clip = session.get(Clip, clip_id)
    if clip is None or clip.is_deleting:
        raise HTTPException(status_code=404, detail="Clip not found.")
    is_owner = user is not None and clip.author_id == user.id
    is_public_ready = (
        clip.is_public
        and clip.status == "ready"
        and not clip.is_hidden
        and not clip.is_deleting
    )
    if not is_owner and not is_public_ready:
        raise HTTPException(status_code=404, detail="Clip not found.")

    storage = request.app.state.storage
    public_dubs = session.scalars(
        select(DubSession)
        .where(
            DubSession.clip_id == clip.id,
            DubSession.is_public.is_(True),
            DubSession.status == "ready",
            DubSession.is_hidden.is_(False),
            DubSession.is_deleting.is_(False),
        )
        .order_by(DubSession.created_at.desc(), DubSession.id.desc())
    ).all()
    return ClipDetailResponse(
        id=clip.id,
        title=clip.title,
        status=clip.status,
        duration_ms=clip.duration_ms,
        error_message=clip.error_message if is_owner else None,
        source_type=clip.source_type,
        original_lang=clip.original_lang,
        target_lang=clip.target_lang,
        is_public=clip.is_public,
        is_hidden=clip.is_hidden,
        created_at=clip.created_at,
        video_url=_presigned_get_url(storage, clip.video_key),
        thumbnail_url=_presigned_get_url(storage, clip.thumbnail_key),
        public_dubs=[
            PublicDubSummary(
                id=dub.id,
                target_lang=dub.target_lang,
                selected_role=dub.selected_role,
                sync_mode=dub.sync_mode,
                created_at=dub.created_at,
                result_video_url=_presigned_get_url(storage, dub.result_video_key),
            )
            for dub in public_dubs
        ],
    )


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
    visibility = (
        Clip.is_public.is_(True)
        & (Clip.status == "ready")
        & Clip.is_hidden.is_(False)
    )
    if user is not None:
        visibility = or_(visibility, Clip.author_id == user.id)
    clip = session.scalar(
        select(Clip).where(
            Clip.id == clip_id,
            Clip.is_deleting.is_(False),
            visibility,
        )
    )
    if clip is None:
        raise HTTPException(status_code=404, detail="Clip not found.")
    return _clip_response(clip)


@router.delete(
    "/{clip_id}",
    response_model=ClipDeleteResponse,
    responses=problem_responses(401, 403, 404, 409, 422, 503),
    openapi_extra={"security": [{"accessTokenCookie": []}]},
)
def delete_clip(
    clip_id: UUID,
    request: Request,
    session: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
):
    try:
        clip = session.scalar(
            select(Clip)
            .where(Clip.id == clip_id, Clip.author_id == user.id)
            .with_for_update()
        )
        if clip is None:
            session.rollback()
            raise HTTPException(status_code=404, detail="Clip not found.")
        if not clip.is_deleting:
            if clip.status == "processing":
                session.rollback()
                raise HTTPException(
                    status_code=409, detail="A clip being processed cannot be deleted."
                )
            rendering_sessions = session.scalar(
                select(func.count())
                .select_from(DubSession)
                .where(
                    DubSession.clip_id == clip_id,
                    DubSession.status == "rendering",
                )
            )
            if (rendering_sessions or 0) > 0:
                session.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="A clip with rendering dub sessions cannot be deleted.",
                )
            foreign_sessions = session.scalar(
                select(func.count())
                .select_from(DubSession)
                .where(
                    DubSession.clip_id == clip_id,
                    DubSession.user_id != clip.author_id,
                )
            )
            if (foreign_sessions or 0) > 0:
                clip.is_public = False
                _commit_or_503(session)
                return ClipDeleteResponse(id=clip_id, outcome="hidden")

        keys = [
            clip.source_key,
            clip.video_key,
            clip.background_audio_key,
            clip.vocals_audio_key,
            clip.thumbnail_key,
        ]
        keys.extend(
            session.scalars(
                select(DubSession.result_video_key).where(
                    DubSession.clip_id == clip_id,
                    DubSession.result_video_key.is_not(None),
                )
            ).all()
        )
        keys.extend(
            session.scalars(
                select(DubTake.audio_key).where(DubTake.clip_id == clip_id)
            ).all()
        )
        clip.is_deleting = True
        _commit_or_503(session)
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to begin clip deletion right now."
        ) from error

    try:
        delete_keys_idempotent(request.app.state.storage, keys)
    except StorageUnavailableError as error:
        raise HTTPException(
            status_code=503, detail="Storage service is unavailable."
        ) from error

    try:
        session.execute(delete(DubSession).where(DubSession.clip_id == clip_id))
        session.execute(delete(Clip).where(Clip.id == clip_id))
        _commit_or_503(session)
    except HTTPException:
        raise
    except Exception as error:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to complete clip deletion right now."
        ) from error
    return ClipDeleteResponse(id=clip_id, outcome="deleted")
