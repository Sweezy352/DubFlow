"""Add expected upload metadata to clips."""

import sqlalchemy as sa

from alembic import op

revision = "0002_clip_upload_metadata"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("clips", sa.Column("source_content_type", sa.Text(), nullable=True))
    op.add_column("clips", sa.Column("source_size_bytes", sa.BigInteger(), nullable=True))
    op.create_check_constraint(
        "ck_clips_source_size_valid",
        "clips",
        "source_size_bytes IS NULL OR (source_size_bytes > 0 AND source_size_bytes <= 1073741824)",
    )


def downgrade():
    op.drop_constraint("ck_clips_source_size_valid", "clips", type_="check")
    op.drop_column("clips", "source_size_bytes")
    op.drop_column("clips", "source_content_type")
