import os
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.auth import ClipStatusResponse

MAX_UPLOAD_BYTES = 1024**3
MULTIPART_THRESHOLD_BYTES = 100 * 1024 * 1024
MULTIPART_PART_SIZE_BYTES = 8 * 1024 * 1024
UPLOAD_URL_EXPIRES_IN_SECONDS = 900

SUPPORTED_VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}


class UploadUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=1024)
    content_type: str = Field(min_length=1, max_length=255)
    file_size: int = Field(strict=True, gt=0, le=MAX_UPLOAD_BYTES)
    sha256: str = Field(min_length=64, max_length=64)
    title: str = Field(min_length=1)
    source_type: Literal["anime", "movie", "game"]
    original_lang: Literal["ja", "en", "ru", "ko", "zh"]
    target_lang: Literal["ru", "en"]
    is_public: bool = Field(strict=True)
    force_upload: bool = Field(default=False, strict=True)

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        if value != value.strip() or not value:
            raise ValueError("filename must not be blank or padded")
        if "\x00" in value or "/" in value or "\\" in value:
            raise ValueError("filename must not contain path separators")
        stem, extension = os.path.splitext(value)
        if not stem or stem in {".", ".."} or extension.lower() not in SUPPORTED_VIDEO_TYPES:
            raise ValueError("filename must use .mp4, .webm, or .mkv")
        return value

    @field_validator("content_type")
    @classmethod
    def validate_content_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in SUPPORTED_VIDEO_TYPES.values():
            raise ValueError("content_type must be a supported video MIME type")
        return normalized

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        normalized = value.strip().lower()
        if len(normalized) != 64 or any(
            character not in "0123456789abcdef" for character in normalized
        ):
            raise ValueError("sha256 must be 64 hexadecimal characters")
        return normalized

    @field_validator("title")
    @classmethod
    def normalize_title(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("title must not be blank")
        return normalized

    @model_validator(mode="after")
    def validate_extension_matches_content_type(self):
        extension = os.path.splitext(self.filename)[1].lower()
        if SUPPORTED_VIDEO_TYPES[extension] != self.content_type:
            raise ValueError("content_type does not match the filename extension")
        return self


class CompletePart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part_number: int = Field(strict=True, ge=1, le=10_000)
    etag: str = Field(
        min_length=1,
        max_length=512,
        validation_alias=AliasChoices("etag", "ETag"),
    )

    @field_validator("etag")
    @classmethod
    def normalize_etag(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("etag must not be blank")
        return normalized


class CompleteClipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    upload_id: str | None = Field(default=None, min_length=1, max_length=2048)
    parts: list[CompletePart] | None = None

    @field_validator("upload_id")
    @classmethod
    def normalize_upload_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("upload_id must not be blank")
        return normalized

    @model_validator(mode="after")
    def validate_multipart_fields(self):
        if (self.upload_id is None) != (self.parts is None):
            raise ValueError("upload_id and parts must be provided together")
        if self.parts is not None:
            if not self.parts:
                raise ValueError("parts must not be empty")
            part_numbers = [part.part_number for part in self.parts]
            if part_numbers != sorted(set(part_numbers)):
                raise ValueError("parts must have unique ascending part numbers")
        return self


class SingleUploadInfo(BaseModel):
    kind: Literal["single"]
    url: str
    content_type: str
    expires_in: int


class MultipartPartUrl(BaseModel):
    part_number: int
    url: str


class MultipartUploadInfo(BaseModel):
    kind: Literal["multipart"]
    upload_id: str
    content_type: str
    part_size: int
    part_count: int
    parts: list[MultipartPartUrl]
    expires_in: int


class DedupSuggestion(BaseModel):
    id: UUID
    title: str
    status: Literal["ready"]


class UploadUrlResponse(BaseModel):
    clip: ClipStatusResponse | None
    upload: Annotated[SingleUploadInfo | MultipartUploadInfo, Field(discriminator="kind")] | None
    dedup_suggestion: DedupSuggestion | None


class ClipSummary(BaseModel):
    id: UUID
    title: str
    source_type: Literal["anime", "movie", "game"]
    original_lang: Literal["ja", "en", "ru", "ko", "zh"]
    target_lang: Literal["ru", "en"]
    duration_ms: int | None
    created_at: datetime


class ClipLibraryResponse(BaseModel):
    items: list[ClipSummary]
    total: int
    limit: int
    offset: int


class PublicDubSummary(BaseModel):
    id: UUID
    target_lang: Literal["ru", "en"]
    selected_role: str | None
    sync_mode: Literal["timed", "free"]
    created_at: datetime
    result_video_url: str | None


class ClipDetailResponse(BaseModel):
    id: UUID
    title: str
    status: Literal["uploading", "processing", "ready", "failed"]
    duration_ms: int | None
    error_message: str | None
    source_type: Literal["anime", "movie", "game"]
    original_lang: Literal["ja", "en", "ru", "ko", "zh"]
    target_lang: Literal["ru", "en"]
    is_public: bool
    is_hidden: bool
    created_at: datetime
    video_url: str | None
    thumbnail_url: str | None
    public_dubs: list[PublicDubSummary]


class ClipPublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_public: bool = Field(strict=True)


class ClipPublicationResponse(BaseModel):
    id: UUID
    is_public: bool


class ClipDeleteResponse(BaseModel):
    id: UUID
    outcome: Literal["deleted", "hidden"]
