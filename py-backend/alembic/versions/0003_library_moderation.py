"""Add library moderation, complaints, audit log, and upload reservations."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_library_moderation"
down_revision = "0002_clip_upload_metadata"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column("is_admin", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "clips",
        sa.Column("is_hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "clips",
        sa.Column("is_deleting", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "dub_sessions",
        sa.Column("is_hidden", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "dub_sessions",
        sa.Column("is_deleting", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    op.create_table(
        "clip_upload_reservations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("clip_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["clip_id"],
            ["clips.id"],
            ondelete="SET NULL",
            name="fk_clip_upload_reservations_clip",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_clip_upload_reservations_user",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_clip_upload_reservations"),
        sa.UniqueConstraint("clip_id", name="uq_clip_upload_reservations_clip"),
    )
    op.create_index(
        "ix_clip_upload_reservations_user_created",
        "clip_upload_reservations",
        ["user_id", sa.text("created_at DESC")],
    )
    op.execute(
        sa.text(
            "INSERT INTO clip_upload_reservations (user_id, clip_id, created_at) "
            "SELECT author_id, id, created_at FROM clips"
        )
    )

    op.create_table(
        "complaints",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("reporter_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default=sa.text("'open'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_by_admin_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "target_type IN ('clip', 'dub_session')", name="ck_complaints_target_type"
        ),
        sa.CheckConstraint(
            "category IN ('copyright', 'inappropriate', 'spam', 'other')",
            name="ck_complaints_category",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'resolved', 'rejected')", name="ck_complaints_status"
        ),
        sa.CheckConstraint(
            "comment IS NULL OR char_length(comment) <= 1000",
            name="ck_complaints_comment_length",
        ),
        sa.CheckConstraint(
            "category <> 'other' OR (comment IS NOT NULL AND btrim(comment) <> '')",
            name="ck_complaints_other_comment_required",
        ),
        sa.ForeignKeyConstraint(
            ["closed_by_admin_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_complaints_closed_by_admin",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_id"], ["users.id"], ondelete="RESTRICT", name="fk_complaints_reporter"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_complaints"),
    )
    op.create_index(
        "ix_complaints_created",
        "complaints",
        [sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_complaints_reporter_created",
        "complaints",
        ["reporter_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "uq_complaints_open_reporter_target",
        "complaints",
        ["reporter_id", "target_type", "target_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )

    op.create_table(
        "admin_audit_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("admin_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("old_value", postgresql.JSONB(), nullable=False),
        sa.Column("new_value", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('hide', 'unhide', 'close_complaint')",
            name="ck_admin_audit_log_action",
        ),
        sa.CheckConstraint(
            "target_type IN ('clip', 'dub_session', 'complaint')",
            name="ck_admin_audit_log_target_type",
        ),
        sa.CheckConstraint("btrim(reason) <> ''", name="ck_admin_audit_log_reason_not_blank"),
        sa.ForeignKeyConstraint(
            ["admin_id"], ["users.id"], ondelete="RESTRICT", name="fk_admin_audit_log_admin"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_admin_audit_log"),
    )
    op.create_index(
        "ix_admin_audit_log_created",
        "admin_audit_log",
        [sa.text("created_at DESC"), sa.text("id DESC")],
    )


def downgrade():
    op.drop_index("ix_admin_audit_log_created", table_name="admin_audit_log")
    op.drop_table("admin_audit_log")
    op.drop_index("uq_complaints_open_reporter_target", table_name="complaints")
    op.drop_index("ix_complaints_reporter_created", table_name="complaints")
    op.drop_index("ix_complaints_created", table_name="complaints")
    op.drop_table("complaints")
    op.drop_index(
        "ix_clip_upload_reservations_user_created", table_name="clip_upload_reservations"
    )
    op.drop_table("clip_upload_reservations")
    op.drop_column("dub_sessions", "is_deleting")
    op.drop_column("dub_sessions", "is_hidden")
    op.drop_column("clips", "is_deleting")
    op.drop_column("clips", "is_hidden")
    op.drop_column("users", "is_admin")
