"""Create the initial DubFlow schema."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_table(
        "clips",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("author_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("original_lang", sa.String(length=5), nullable=False),
        sa.Column("target_lang", sa.String(length=5), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default=sa.text("'uploading'"), nullable=False
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("source_key", sa.Text(), nullable=False),
        sa.Column("video_key", sa.Text(), nullable=True),
        sa.Column("background_audio_key", sa.Text(), nullable=True),
        sa.Column("vocals_audio_key", sa.Text(), nullable=True),
        sa.Column("thumbnail_key", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source_type IN ('anime', 'movie', 'game')", name="ck_clips_source_type"
        ),
        sa.CheckConstraint(
            "original_lang IN ('ja', 'en', 'ru', 'ko', 'zh')", name="ck_clips_original_lang"
        ),
        sa.CheckConstraint("target_lang IN ('ru', 'en')", name="ck_clips_target_lang"),
        sa.CheckConstraint(
            "status IN ('uploading', 'processing', 'ready', 'failed')", name="ck_clips_status"
        ),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms > 0", name="ck_clips_duration_positive"
        ),
        sa.ForeignKeyConstraint(
            ["author_id"], ["users.id"], ondelete="RESTRICT", name="fk_clips_author"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_clips"),
    )
    op.create_index(
        "ix_clips_author_created",
        "clips",
        ["author_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_clips_public_catalog_created",
        "clips",
        ["source_type", sa.text("created_at DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("is_public AND status = 'ready'"),
    )
    op.create_index(
        "ix_clips_sha256",
        "clips",
        ["sha256"],
        postgresql_where=sa.text("sha256 IS NOT NULL"),
    )
    op.create_table(
        "clip_segments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("clip_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("source_start_ms", sa.Integer(), nullable=False),
        sa.Column("source_end_ms", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("speaker_label", sa.Text(), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=True),
        sa.CheckConstraint("order_index >= 0", name="ck_clip_segments_order_nonnegative"),
        sa.CheckConstraint(
            "source_end_ms > source_start_ms", name="ck_clip_segments_source_interval"
        ),
        sa.CheckConstraint("end_ms > start_ms", name="ck_clip_segments_output_interval"),
        sa.ForeignKeyConstraint(
            ["clip_id"], ["clips.id"], ondelete="CASCADE", name="fk_clip_segments_clip"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_clip_segments"),
        sa.UniqueConstraint("clip_id", "order_index", name="uq_clip_segments_clip_order"),
        sa.UniqueConstraint("id", "clip_id", name="uq_clip_segments_id_clip"),
    )
    op.create_table(
        "clip_translations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("segment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lang_code", sa.String(length=5), nullable=False),
        sa.Column("translated_text", sa.Text(), nullable=False),
        sa.CheckConstraint("lang_code IN ('ru', 'en')", name="ck_clip_translations_lang_code"),
        sa.ForeignKeyConstraint(
            ["segment_id"],
            ["clip_segments.id"],
            ondelete="CASCADE",
            name="fk_clip_translations_segment",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_clip_translations"),
        sa.UniqueConstraint(
            "segment_id", "lang_code", name="uq_clip_translations_segment_language"
        ),
    )
    op.create_table(
        "dub_sessions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("clip_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_lang", sa.String(length=5), nullable=False),
        sa.Column("selected_role", sa.Text(), nullable=True),
        sa.Column(
            "sync_mode", sa.String(length=16), server_default=sa.text("'timed'"), nullable=False
        ),
        sa.Column(
            "status", sa.String(length=16), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("result_video_key", sa.Text(), nullable=True),
        sa.Column("is_public", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("target_lang IN ('ru', 'en')", name="ck_dub_sessions_target_lang"),
        sa.CheckConstraint("sync_mode IN ('timed', 'free')", name="ck_dub_sessions_sync_mode"),
        sa.CheckConstraint(
            "status IN ('draft', 'rendering', 'ready', 'failed')", name="ck_dub_sessions_status"
        ),
        sa.ForeignKeyConstraint(
            ["clip_id"], ["clips.id"], ondelete="RESTRICT", name="fk_dub_sessions_clip"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="RESTRICT", name="fk_dub_sessions_user"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dub_sessions"),
        sa.UniqueConstraint("id", "clip_id", name="uq_dub_sessions_id_clip"),
    )
    op.create_index(
        "ix_dub_sessions_user_created",
        "dub_sessions",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_dub_sessions_clip_created",
        "dub_sessions",
        ["clip_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_dub_sessions_public_clip_created",
        "dub_sessions",
        ["clip_id", sa.text("created_at DESC")],
        postgresql_where=sa.text("is_public AND status = 'ready'"),
    )
    op.create_table(
        "dub_takes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("clip_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("segment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("audio_key", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms > 0", name="ck_dub_takes_duration_positive"
        ),
        sa.ForeignKeyConstraint(
            ["segment_id", "clip_id"],
            ["clip_segments.id", "clip_segments.clip_id"],
            ondelete="RESTRICT",
            name="fk_dub_takes_segment_clip",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "clip_id"],
            ["dub_sessions.id", "dub_sessions.clip_id"],
            ondelete="CASCADE",
            name="fk_dub_takes_session_clip",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_dub_takes"),
        sa.UniqueConstraint("session_id", "segment_id", name="uq_dub_takes_session_segment"),
    )
    op.create_index("ix_dub_takes_session_clip", "dub_takes", ["session_id", "clip_id"])
    op.create_index("ix_dub_takes_segment_clip", "dub_takes", ["segment_id", "clip_id"])


def downgrade():
    op.drop_index("ix_dub_takes_segment_clip", table_name="dub_takes")
    op.drop_index("ix_dub_takes_session_clip", table_name="dub_takes")
    op.drop_table("dub_takes")
    op.drop_index("ix_dub_sessions_public_clip_created", table_name="dub_sessions")
    op.drop_index("ix_dub_sessions_clip_created", table_name="dub_sessions")
    op.drop_index("ix_dub_sessions_user_created", table_name="dub_sessions")
    op.drop_table("dub_sessions")
    op.drop_table("clip_translations")
    op.drop_table("clip_segments")
    op.drop_index("ix_clips_sha256", table_name="clips")
    op.drop_index("ix_clips_public_catalog_created", table_name="clips")
    op.drop_index("ix_clips_author_created", table_name="clips")
    op.drop_table("clips")
    op.drop_table("users")
