import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from alembic import command
from app.models import Base

pytestmark = pytest.mark.integration

BACKEND_ROOT = Path(__file__).parents[2]
ALEMBIC_CONFIG = BACKEND_ROOT / "alembic.ini"


@pytest.fixture
def migrated_database():
    engine = create_engine(os.environ["DATABASE_URL"])
    schema = f"test_{uuid4().hex}"

    with engine.connect() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.commit()
        connection.execute(text(f'SET search_path TO "{schema}"'))
        connection.commit()

        config = Config(str(ALEMBIC_CONFIG))
        config.attributes["connection"] = connection
        migrated = False
        try:
            command.upgrade(config, "head")
            connection.commit()
            migrated = True
            yield connection, config
        finally:
            if migrated:
                command.downgrade(config, "base")
                connection.commit()
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            connection.commit()

    engine.dispose()


def _insert_user(connection, suffix="one"):
    return connection.execute(
        text(
            "INSERT INTO users (username, email, password_hash) "
            "VALUES (:username, :email, 'test-hash') RETURNING id"
        ),
        {"username": f"user-{suffix}", "email": f"{suffix}@example.test"},
    ).scalar_one()


def _insert_clip(connection, author_id, suffix="one", **overrides):
    values = {
        "author_id": author_id,
        "title": f"Clip {suffix}",
        "source_type": "anime",
        "original_lang": "ja",
        "target_lang": "en",
        "source_key": f"raw/clips/{suffix}/source.mp4",
    }
    values.update(overrides)
    return connection.execute(
        text(
            "INSERT INTO clips "
            "(author_id, title, source_type, original_lang, target_lang, source_key) "
            "VALUES (:author_id, :title, :source_type, :original_lang, :target_lang, :source_key) "
            "RETURNING id"
        ),
        values,
    ).scalar_one()


def _insert_segment(connection, clip_id, order_index=0, **overrides):
    values = {
        "clip_id": clip_id,
        "order_index": order_index,
        "source_start_ms": 100,
        "source_end_ms": 900,
        "start_ms": 0,
        "end_ms": 800,
    }
    values.update(overrides)
    return connection.execute(
        text(
            "INSERT INTO clip_segments "
            "(clip_id, order_index, source_start_ms, source_end_ms, start_ms, end_ms) "
            "VALUES (:clip_id, :order_index, :source_start_ms, :source_end_ms, :start_ms, :end_ms) "
            "RETURNING id"
        ),
        values,
    ).scalar_one()


def _assert_integrity_error(connection, statement, values):
    with pytest.raises(IntegrityError):
        with connection.begin_nested():
            connection.execute(text(statement), values)


def _table_names(connection):
    return set(
        connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' "
                "AND table_name <> 'alembic_version'"
            )
        ).scalars()
    )


def test_migrations_support_upgrade_downgrade_and_repeat_upgrade(migrated_database):
    connection, config = migrated_database
    expected_tables = {
        "users",
        "clips",
        "clip_segments",
        "clip_translations",
        "dub_sessions",
        "dub_takes",
        "clip_upload_reservations",
        "complaints",
        "admin_audit_log",
    }
    assert _table_names(connection) == expected_tables
    assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []

    command.downgrade(config, "base")
    connection.commit()
    assert _table_names(connection) == set()

    command.upgrade(config, "head")
    connection.commit()
    command.upgrade(config, "head")
    connection.commit()
    assert _table_names(connection) == expected_tables


def test_required_columns_defaults_and_enum_checks(migrated_database):
    connection, _ = migrated_database
    columns = {
        (row.table_name, row.column_name): (row.data_type, row.is_nullable)
        for row in connection.execute(
            text(
                "SELECT table_name, column_name, data_type, is_nullable "
                "FROM information_schema.columns WHERE table_schema = current_schema()"
            )
        )
    }
    assert columns[("clips", "target_lang")][1] == "NO"
    assert columns[("clips", "created_at")][0] == "timestamp with time zone"
    assert columns[("dub_takes", "updated_at")][0] == "timestamp with time zone"

    author_id = _insert_user(connection)
    clip_id = _insert_clip(connection, author_id)
    clip = connection.execute(
        text("SELECT status, is_public, id FROM clips WHERE id = :id"), {"id": clip_id}
    ).one()
    assert (clip.status, clip.is_public) == ("uploading", False)
    assert clip.id is not None

    _assert_integrity_error(
        connection,
        "INSERT INTO users (username, email, password_hash) "
        "VALUES ('another-user', 'one@example.test', 'test-hash')",
        {},
    )

    for column, value in (
        ("source_type", "book"),
        ("original_lang", "fr"),
        ("target_lang", "ja"),
    ):
        _assert_integrity_error(
            connection,
            "INSERT INTO clips "
            "(author_id, title, source_type, original_lang, target_lang, source_key) "
            "VALUES (:author_id, 'invalid', :source_type, :original_lang, "
            ":target_lang, :source_key)",
            {
                "author_id": author_id,
                "source_type": value if column == "source_type" else "anime",
                "original_lang": value if column == "original_lang" else "ja",
                "target_lang": value if column == "target_lang" else "en",
                "source_key": f"raw/invalid/{column}",
            },
        )

    _assert_integrity_error(
        connection,
        "INSERT INTO clips "
        "(author_id, title, source_type, original_lang, target_lang, status, source_key) "
        "VALUES (:author_id, 'invalid', 'anime', 'ja', 'en', 'deleted', 'raw/invalid/status')",
        {"author_id": author_id},
    )

    _assert_integrity_error(
        connection,
        "INSERT INTO clips (author_id, title, source_type, original_lang, source_key) "
        "VALUES (:author_id, 'missing-target', 'anime', 'ja', 'raw/missing-target')",
        {"author_id": author_id},
    )


def test_segment_and_translation_checks_and_uniqueness(migrated_database):
    connection, _ = migrated_database
    author_id = _insert_user(connection)
    clip_id = _insert_clip(connection, author_id)
    segment_id = _insert_segment(connection, clip_id)

    for values in (
        {"source_start_ms": 500, "source_end_ms": 500, "start_ms": 0, "end_ms": 400},
        {"source_start_ms": 100, "source_end_ms": 900, "start_ms": 400, "end_ms": 400},
    ):
        _assert_integrity_error(
            connection,
            "INSERT INTO clip_segments "
            "(clip_id, order_index, source_start_ms, source_end_ms, start_ms, end_ms) "
            "VALUES (:clip_id, :order_index, :source_start_ms, :source_end_ms, :start_ms, :end_ms)",
            {"clip_id": clip_id, "order_index": 1, **values},
        )

    _assert_integrity_error(
        connection,
        "INSERT INTO clip_segments "
        "(clip_id, order_index, source_start_ms, source_end_ms, start_ms, end_ms) "
        "VALUES (:clip_id, 0, 100, 900, 0, 800)",
        {"clip_id": clip_id},
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO clip_translations (segment_id, lang_code, translated_text) "
        "VALUES (:segment_id, 'ja', 'invalid language')",
        {"segment_id": segment_id},
    )

    connection.execute(
        text(
            "INSERT INTO clip_translations (segment_id, lang_code, translated_text) "
            "VALUES (:segment_id, 'en', 'translation')"
        ),
        {"segment_id": segment_id},
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO clip_translations (segment_id, lang_code, translated_text) "
        "VALUES (:segment_id, 'en', 'duplicate')",
        {"segment_id": segment_id},
    )


def test_session_take_constraints_and_delete_policies(migrated_database):
    connection, _ = migrated_database
    author_id = _insert_user(connection)
    clip_id = _insert_clip(connection, author_id, suffix="parent")
    other_clip_id = _insert_clip(connection, author_id, suffix="other")
    segment_id = _insert_segment(connection, clip_id)
    other_segment_id = _insert_segment(connection, other_clip_id)
    session_id = connection.execute(
        text(
            "INSERT INTO dub_sessions (clip_id, user_id, target_lang) "
            "VALUES (:clip_id, :user_id, 'en') RETURNING id"
        ),
        {"clip_id": clip_id, "user_id": author_id},
    ).scalar_one()

    _assert_integrity_error(
        connection,
        "INSERT INTO dub_takes (session_id, clip_id, segment_id, audio_key) "
        "VALUES (:session_id, :clip_id, :segment_id, 'takes/invalid.webm')",
        {
            "session_id": session_id,
            "clip_id": clip_id,
            "segment_id": other_segment_id,
        },
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO dub_sessions (clip_id, user_id, target_lang, sync_mode) "
        "VALUES (:clip_id, :user_id, 'en', 'instant')",
        {"clip_id": clip_id, "user_id": author_id},
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO dub_sessions (clip_id, user_id, target_lang, status) "
        "VALUES (:clip_id, :user_id, 'en', 'deleted')",
        {"clip_id": clip_id, "user_id": author_id},
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO dub_sessions (clip_id, user_id, target_lang) "
        "VALUES (:clip_id, :user_id, 'ja')",
        {"clip_id": clip_id, "user_id": author_id},
    )
    _assert_integrity_error(
        connection,
        "DELETE FROM clips WHERE id = :clip_id",
        {"clip_id": clip_id},
    )
    _assert_integrity_error(
        connection,
        "DELETE FROM users WHERE id = :author_id",
        {"author_id": author_id},
    )

    connection.execute(
        text(
            "INSERT INTO dub_takes (session_id, clip_id, segment_id, audio_key) "
            "VALUES (:session_id, :clip_id, :segment_id, 'takes/valid.webm')"
        ),
        {"session_id": session_id, "clip_id": clip_id, "segment_id": segment_id},
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO dub_takes (session_id, clip_id, segment_id, audio_key) "
        "VALUES (:session_id, :clip_id, :segment_id, 'takes/duplicate.webm')",
        {"session_id": session_id, "clip_id": clip_id, "segment_id": segment_id},
    )
    _assert_integrity_error(
        connection,
        "INSERT INTO dub_takes (session_id, clip_id, segment_id, audio_key, duration_ms) "
        "VALUES (:session_id, :clip_id, :segment_id, 'takes/negative.webm', 0)",
        {"session_id": session_id, "clip_id": clip_id, "segment_id": segment_id},
    )
    _assert_integrity_error(
        connection,
        "DELETE FROM clip_segments WHERE id = :segment_id",
        {"segment_id": segment_id},
    )
    connection.execute(
        text(
            "INSERT INTO clip_translations (segment_id, lang_code, translated_text) "
            "VALUES (:segment_id, 'en', 'to cascade')"
        ),
        {"segment_id": segment_id},
    )

    connection.execute(
        text("DELETE FROM dub_sessions WHERE id = :session_id"), {"session_id": session_id}
    )
    assert (
        connection.execute(
            text("SELECT count(*) FROM dub_takes WHERE session_id = :session_id"),
            {"session_id": session_id},
        ).scalar_one()
        == 0
    )
    connection.execute(text("DELETE FROM clips WHERE id = :clip_id"), {"clip_id": clip_id})
    assert (
        connection.execute(
            text("SELECT count(*) FROM clip_segments WHERE id = :segment_id"),
            {"segment_id": segment_id},
        ).scalar_one()
        == 0
    )
    assert (
        connection.execute(
            text("SELECT count(*) FROM clip_translations WHERE segment_id = :segment_id"),
            {"segment_id": segment_id},
        ).scalar_one()
        == 0
    )


def test_t1_2_columns_defaults_constraints_and_reservation_fk(migrated_database):
    connection, _ = migrated_database
    author_id = _insert_user(connection, "t12-schema")
    user_row = connection.execute(
        text("SELECT is_admin FROM users WHERE id = :id"), {"id": author_id}
    ).one()
    assert user_row.is_admin is False

    clip_id = _insert_clip(connection, author_id, suffix="t12-parent")
    clip_row = connection.execute(
        text("SELECT is_hidden, is_deleting FROM clips WHERE id = :id"), {"id": clip_id}
    ).one()
    assert (clip_row.is_hidden, clip_row.is_deleting) == (False, False)

    session_id = connection.execute(
        text(
            "INSERT INTO dub_sessions (clip_id, user_id, target_lang) "
            "VALUES (:clip_id, :user_id, 'en') RETURNING id"
        ),
        {"clip_id": clip_id, "user_id": author_id},
    ).scalar_one()
    session_row = connection.execute(
        text("SELECT is_hidden, is_deleting FROM dub_sessions WHERE id = :id"),
        {"id": session_id},
    ).one()
    assert (session_row.is_hidden, session_row.is_deleting) == (False, False)

    reservation_id = connection.execute(
        text(
            "INSERT INTO clip_upload_reservations (user_id, clip_id) "
            "VALUES (:user_id, :clip_id) RETURNING id"
        ),
        {"user_id": author_id, "clip_id": clip_id},
    ).scalar_one()
    connection.execute(text("DELETE FROM dub_sessions WHERE id = :id"), {"id": session_id})
    connection.execute(text("DELETE FROM clips WHERE id = :id"), {"id": clip_id})
    reservation = connection.execute(
        text(
            "SELECT user_id, clip_id FROM clip_upload_reservations WHERE id = :id"
        ),
        {"id": reservation_id},
    ).one()
    assert str(reservation.user_id) == str(author_id)
    assert reservation.clip_id is None
    connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": author_id})
    assert (
        connection.execute(
            text("SELECT count(*) FROM clip_upload_reservations WHERE id = :id"),
            {"id": reservation_id},
        ).scalar_one()
        == 0
    )


def test_t1_2_complaint_and_audit_constraints(migrated_database):
    connection, _ = migrated_database
    reporter_id = _insert_user(connection, "t12-reporter")
    target_id = _insert_clip(connection, reporter_id, suffix="t12-target")

    for target_type, category, comment, status, _column in (
        ("user", "spam", None, "open", "target_type"),
        ("clip", "legal", None, "open", "category"),
        ("clip", "spam", None, "pending", "status"),
        ("clip", "other", None, "open", "other-comment"),
        ("clip", "other", "   ", "open", "blank-other-comment"),
        ("clip", "spam", "x" * 1001, "open", "long-comment"),
    ):
        _assert_integrity_error(
            connection,
            "INSERT INTO complaints "
            "(reporter_id, target_type, target_id, category, comment, status) "
            "VALUES (:reporter_id, :target_type, :target_id, :category, :comment, :status)",
            {
                "reporter_id": reporter_id,
                "target_type": target_type,
                "target_id": target_id,
                "category": category,
                "comment": comment,
                "status": status,
            },
        )

    complaint_id = connection.execute(
        text(
            "INSERT INTO complaints "
            "(reporter_id, target_type, target_id, category, comment) "
            "VALUES (:reporter_id, 'clip', :target_id, 'other', 'details') RETURNING id"
        ),
        {"reporter_id": reporter_id, "target_id": target_id},
    ).scalar_one()
    complaint = connection.execute(
        text("SELECT status, closed_at, closed_by_admin_id FROM complaints WHERE id = :id"),
        {"id": complaint_id},
    ).one()
    assert (complaint.status, complaint.closed_at, complaint.closed_by_admin_id) == (
        "open",
        None,
        None,
    )

    _assert_integrity_error(
        connection,
        "INSERT INTO complaints "
        "(reporter_id, target_type, target_id, category) "
        "VALUES (:reporter_id, 'clip', :target_id, 'spam')",
        {"reporter_id": reporter_id, "target_id": target_id},
    )
    connection.execute(
        text("UPDATE complaints SET status = 'resolved', closed_at = now() WHERE id = :id"),
        {"id": complaint_id},
    )
    connection.execute(
        text(
            "INSERT INTO complaints "
            "(reporter_id, target_type, target_id, category) "
            "VALUES (:reporter_id, 'clip', :target_id, 'spam')"
        ),
        {"reporter_id": reporter_id, "target_id": target_id},
    )
    connection.execute(text("DELETE FROM clips WHERE id = :id"), {"id": target_id})
    assert (
        connection.execute(
            text("SELECT count(*) FROM complaints WHERE target_id = :target_id"),
            {"target_id": target_id},
        ).scalar_one()
        == 2
    )

    for action, target_type, reason in (
        ("delete_all", "clip", "reason"),
        ("hide", "user", "reason"),
        ("hide", "clip", ""),
    ):
        _assert_integrity_error(
            connection,
            "INSERT INTO admin_audit_log "
            "(admin_id, action, target_type, target_id, reason, old_value, new_value) "
            "VALUES (:admin_id, :action, :target_type, :target_id, :reason, "
            "'false'::jsonb, 'true'::jsonb)",
            {
                "admin_id": reporter_id,
                "action": action,
                "target_type": target_type,
                "target_id": target_id,
                "reason": reason,
            },
        )
    _assert_integrity_error(
        connection,
        "INSERT INTO admin_audit_log "
        "(admin_id, action, target_type, target_id, reason, old_value, new_value) "
        "VALUES (:admin_id, 'hide', 'clip', :target_id, 'reason', "
        "'false'::jsonb, 'true'::jsonb)",
        {"admin_id": uuid4(), "target_id": target_id},
    )
    connection.execute(
        text(
            "INSERT INTO admin_audit_log "
            "(admin_id, action, target_type, target_id, reason, old_value, new_value) "
            "VALUES (:admin_id, 'hide', 'clip', :target_id, 'reason', "
            "'false'::jsonb, 'true'::jsonb)"
        ),
        {"admin_id": reporter_id, "target_id": target_id},
    )
    audit = connection.execute(
        text(
            "SELECT action, target_type, target_id, reason, old_value, new_value "
            "FROM admin_audit_log WHERE admin_id = :admin_id"
        ),
        {"admin_id": reporter_id},
    ).one()
    assert audit.action == "hide"
    assert audit.target_type == "clip"
    assert str(audit.target_id) == str(target_id)
    assert audit.reason == "reason"
    assert (audit.old_value, audit.new_value) == (False, True)


def test_t1_2_migration_backfills_upload_reservations_for_existing_clips():
    engine = create_engine(os.environ["DATABASE_URL"])
    schema = f"test_{uuid4().hex}"
    connection = engine.connect()
    try:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.commit()
        connection.execute(text(f'SET search_path TO "{schema}"'))
        connection.commit()
        config = Config(str(ALEMBIC_CONFIG))
        config.attributes["connection"] = connection
        command.upgrade(config, "0002_clip_upload_metadata")
        connection.commit()
        user_id = connection.execute(
            text(
                "INSERT INTO users (username, email, password_hash) "
                "VALUES ('backfill-user', 'backfill@example.test', 'hash') RETURNING id"
            )
        ).scalar_one()
        clip_id, created_at = connection.execute(
            text(
                "INSERT INTO clips "
                "(author_id, title, source_type, original_lang, target_lang, source_key, "
                "created_at) VALUES (:author_id, 'Legacy', 'anime', 'ja', 'en', "
                "'raw/clips/legacy/source.mp4', now() - interval '2 days') RETURNING id, created_at"
            ),
            {"author_id": user_id},
        ).one()
        connection.commit()

        command.upgrade(config, "head")
        connection.commit()
        reservation = connection.execute(
            text(
                "SELECT user_id, clip_id, created_at FROM clip_upload_reservations "
                "WHERE clip_id = :clip_id"
            ),
            {"clip_id": clip_id},
        ).one()
        assert str(reservation.user_id) == str(user_id)
        assert str(reservation.clip_id) == str(clip_id)
        assert reservation.created_at == created_at
    finally:
        connection.rollback()
        connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        connection.commit()
        connection.close()
        engine.dispose()
