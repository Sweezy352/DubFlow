from datetime import datetime
from uuid import UUID as UUIDValue

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={"pk": "pk_%(table_name)s"})


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        UniqueConstraint("email", name="uq_users_email"),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    username: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Clip(Base):
    __tablename__ = "clips"
    __table_args__ = (
        CheckConstraint("source_type IN ('anime', 'movie', 'game')", name="ck_clips_source_type"),
        CheckConstraint(
            "original_lang IN ('ja', 'en', 'ru', 'ko', 'zh')",
            name="ck_clips_original_lang",
        ),
        CheckConstraint("target_lang IN ('ru', 'en')", name="ck_clips_target_lang"),
        CheckConstraint(
            "status IN ('uploading', 'processing', 'ready', 'failed')",
            name="ck_clips_status",
        ),
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms > 0", name="ck_clips_duration_positive"
        ),
        CheckConstraint(
            "source_size_bytes IS NULL OR "
            "(source_size_bytes > 0 AND source_size_bytes <= 1073741824)",
            name="ck_clips_source_size_valid",
        ),
        Index(
            "ix_clips_author_created",
            "author_id",
            desc("created_at"),
            desc("id"),
        ),
        Index(
            "ix_clips_public_catalog_created",
            "source_type",
            desc("created_at"),
            desc("id"),
            postgresql_where=text("is_public AND status = 'ready'"),
        ),
        Index(
            "ix_clips_sha256",
            "sha256",
            postgresql_where=text("sha256 IS NOT NULL"),
        ),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    author_id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_clips_author", ondelete="RESTRICT"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    original_lang: Mapped[str] = mapped_column(String(5), nullable=False)
    target_lang: Mapped[str] = mapped_column(String(5), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'uploading'")
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_deleting: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    sha256: Mapped[str | None] = mapped_column(String(64))
    source_key: Mapped[str] = mapped_column(Text, nullable=False)
    source_content_type: Mapped[str | None] = mapped_column(Text)
    source_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    video_key: Mapped[str | None] = mapped_column(Text)
    background_audio_key: Mapped[str | None] = mapped_column(Text)
    vocals_audio_key: Mapped[str | None] = mapped_column(Text)
    thumbnail_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class ClipSegment(Base):
    __tablename__ = "clip_segments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["clip_id"], ["clips.id"], ondelete="CASCADE", name="fk_clip_segments_clip"
        ),
        UniqueConstraint("clip_id", "order_index", name="uq_clip_segments_clip_order"),
        UniqueConstraint("id", "clip_id", name="uq_clip_segments_id_clip"),
        CheckConstraint("order_index >= 0", name="ck_clip_segments_order_nonnegative"),
        CheckConstraint("source_end_ms > source_start_ms", name="ck_clip_segments_source_interval"),
        CheckConstraint("end_ms > start_ms", name="ck_clip_segments_output_interval"),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    clip_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker_label: Mapped[str | None] = mapped_column(Text)
    original_text: Mapped[str | None] = mapped_column(Text)


class ClipTranslation(Base):
    __tablename__ = "clip_translations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["segment_id"],
            ["clip_segments.id"],
            ondelete="CASCADE",
            name="fk_clip_translations_segment",
        ),
        UniqueConstraint("segment_id", "lang_code", name="uq_clip_translations_segment_language"),
        CheckConstraint("lang_code IN ('ru', 'en')", name="ck_clip_translations_lang_code"),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    segment_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    lang_code: Mapped[str] = mapped_column(String(5), nullable=False)
    translated_text: Mapped[str] = mapped_column(Text, nullable=False)


class DubSession(Base):
    __tablename__ = "dub_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["clip_id"], ["clips.id"], ondelete="RESTRICT", name="fk_dub_sessions_clip"
        ),
        ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="RESTRICT", name="fk_dub_sessions_user"
        ),
        UniqueConstraint("id", "clip_id", name="uq_dub_sessions_id_clip"),
        CheckConstraint("target_lang IN ('ru', 'en')", name="ck_dub_sessions_target_lang"),
        CheckConstraint("sync_mode IN ('timed', 'free')", name="ck_dub_sessions_sync_mode"),
        CheckConstraint(
            "status IN ('draft', 'rendering', 'ready', 'failed')",
            name="ck_dub_sessions_status",
        ),
        Index("ix_dub_sessions_user_created", "user_id", desc("created_at")),
        Index("ix_dub_sessions_clip_created", "clip_id", desc("created_at")),
        Index(
            "ix_dub_sessions_public_clip_created",
            "clip_id",
            desc("created_at"),
            postgresql_where=text("is_public AND status = 'ready'"),
        ),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    clip_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    user_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    target_lang: Mapped[str] = mapped_column(String(5), nullable=False)
    selected_role: Mapped[str | None] = mapped_column(Text)
    sync_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'timed'")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'draft'"))
    error_message: Mapped[str | None] = mapped_column(Text)
    result_video_key: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    is_deleting: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class DubTake(Base):
    __tablename__ = "dub_takes"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "clip_id"],
            ["dub_sessions.id", "dub_sessions.clip_id"],
            ondelete="CASCADE",
            name="fk_dub_takes_session_clip",
        ),
        ForeignKeyConstraint(
            ["segment_id", "clip_id"],
            ["clip_segments.id", "clip_segments.clip_id"],
            ondelete="RESTRICT",
            name="fk_dub_takes_segment_clip",
        ),
        UniqueConstraint("session_id", "segment_id", name="uq_dub_takes_session_segment"),
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms > 0", name="ck_dub_takes_duration_positive"
        ),
        Index("ix_dub_takes_session_clip", "session_id", "clip_id"),
        Index("ix_dub_takes_segment_clip", "segment_id", "clip_id"),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    clip_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    segment_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    audio_key: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=func.now(),
    )


class ClipUploadReservation(Base):
    __tablename__ = "clip_upload_reservations"
    __table_args__ = (
        UniqueConstraint("clip_id", name="uq_clip_upload_reservations_clip"),
        ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_clip_upload_reservations_user",
        ),
        ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            ondelete="SET NULL",
            name="fk_clip_upload_reservations_clip",
        ),
        Index(
            "ix_clip_upload_reservations_user_created",
            "user_id",
            desc("created_at"),
        ),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    clip_id: Mapped[UUIDValue | None] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (
        CheckConstraint(
            "target_type IN ('clip', 'dub_session')", name="ck_complaints_target_type"
        ),
        CheckConstraint(
            "category IN ('copyright', 'inappropriate', 'spam', 'other')",
            name="ck_complaints_category",
        ),
        CheckConstraint(
            "status IN ('open', 'resolved', 'rejected')", name="ck_complaints_status"
        ),
        CheckConstraint(
            "comment IS NULL OR char_length(comment) <= 1000",
            name="ck_complaints_comment_length",
        ),
        CheckConstraint(
            "category <> 'other' OR (comment IS NOT NULL AND btrim(comment) <> '')",
            name="ck_complaints_other_comment_required",
        ),
        ForeignKeyConstraint(
            ["reporter_id"], ["users.id"], ondelete="RESTRICT", name="fk_complaints_reporter"
        ),
        ForeignKeyConstraint(
            ["closed_by_admin_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_complaints_closed_by_admin",
        ),
        Index(
            "ix_complaints_created",
            desc("created_at"),
            desc("id"),
        ),
        Index(
            "ix_complaints_reporter_created",
            "reporter_id",
            desc("created_at"),
            desc("id"),
        ),
        Index(
            "uq_complaints_open_reporter_target",
            "reporter_id",
            "target_type",
            "target_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    reporter_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'open'")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by_admin_id: Mapped[UUIDValue | None] = mapped_column(PG_UUID(as_uuid=True))


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_log"
    __table_args__ = (
        CheckConstraint(
            "action IN ('hide', 'unhide', 'close_complaint')",
            name="ck_admin_audit_log_action",
        ),
        CheckConstraint(
            "target_type IN ('clip', 'dub_session', 'complaint')",
            name="ck_admin_audit_log_target_type",
        ),
        CheckConstraint("btrim(reason) <> ''", name="ck_admin_audit_log_reason_not_blank"),
        ForeignKeyConstraint(
            ["admin_id"], ["users.id"], ondelete="RESTRICT", name="fk_admin_audit_log_admin"
        ),
        Index(
            "ix_admin_audit_log_created",
            desc("created_at"),
            desc("id"),
        ),
    )

    id: Mapped[UUIDValue] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    admin_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_id: Mapped[UUIDValue] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    old_value: Mapped[object] = mapped_column(JSONB, nullable=False)
    new_value: Mapped[object] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
