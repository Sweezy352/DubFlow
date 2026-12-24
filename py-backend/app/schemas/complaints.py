from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ComplaintCategory = Literal["copyright", "inappropriate", "spam", "other"]
ComplaintTargetType = Literal["clip", "dub_session"]
ComplaintStatus = Literal["open", "resolved", "rejected"]


class ComplaintCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: ComplaintTargetType
    target_id: UUID
    category: ComplaintCategory
    comment: str | None = Field(default=None, max_length=1000)

    @field_validator("comment")
    @classmethod
    def normalize_comment(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @model_validator(mode="after")
    def require_comment_for_other(self):
        if self.category == "other" and self.comment is None:
            raise ValueError("comment is required when category is other")
        return self


class ComplaintReceipt(BaseModel):
    id: UUID
    target_type: ComplaintTargetType
    target_id: UUID
    category: ComplaintCategory
    comment: str | None
    created_at: datetime


class AdminComplaintResponse(BaseModel):
    id: UUID
    reporter_id: UUID
    target_type: ComplaintTargetType
    target_id: UUID
    category: ComplaintCategory
    comment: str | None
    status: ComplaintStatus
    created_at: datetime
    closed_at: datetime | None
    closed_by_admin_id: UUID | None


class AdminComplaintListResponse(BaseModel):
    items: list[AdminComplaintResponse]
    total: int
    limit: int
    offset: int


class ComplaintCloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved", "rejected"]
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason must not be blank")
        return normalized


class ModerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_hidden: bool = Field(strict=True)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("reason must not be blank")
        return normalized


class ModerationResponse(BaseModel):
    target_type: ComplaintTargetType
    target_id: UUID
    is_hidden: bool
