import os
import secrets
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.main import app
from app.services.s3 import S3Storage

BACKEND_ROOT = Path(__file__).parents[2]
ALEMBIC_CONFIG = BACKEND_ROOT / "alembic.ini"


def upgrade_database():
    command.upgrade(Config(str(ALEMBIC_CONFIG)), "head")


def new_client():
    address = "127." + ".".join(str(secrets.randbelow(256)) for _ in range(3))
    return TestClient(app, client=(address, 12345))


def register(client, prefix, name):
    credentials = {
        "username": f"{name}-{prefix}",
        "email": f"{prefix}-{name}@example.test",
        "password": "a-test-password",
    }
    response = client.post("/api/auth/register", json=credentials)
    assert response.status_code == 201, response.text
    return response.json()


def csrf_headers(client):
    return {"X-CSRF-Token": client.cookies.get("csrf_token")}


def assert_problem(response, status):
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"] == "about:blank"
    assert body["title"]
    assert body["status"] == status
    assert isinstance(body["detail"], str) and body["detail"]
    assert isinstance(body["instance"], str) and body["instance"]
    return body


def assert_equivalent_not_found(left, right):
    assert left.status_code == right.status_code == 404
    left_body = assert_problem(left, 404)
    right_body = assert_problem(right, 404)
    for key in ("type", "title", "status", "detail"):
        assert left_body[key] == right_body[key]


def _engine():
    return create_engine(os.environ["DATABASE_URL"])


def fetch_one(statement, **params):
    engine = _engine()
    try:
        with engine.connect() as connection:
            return dict(
                connection.execute(text(statement), params).mappings().one()
            )
    finally:
        engine.dispose()


def fetch_all(statement, **params):
    engine = _engine()
    try:
        with engine.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(text(statement), params).mappings().all()
            ]
    finally:
        engine.dispose()


def execute(statement, **params):
    engine = _engine()
    try:
        with engine.begin() as connection:
            return connection.execute(text(statement), params)
    finally:
        engine.dispose()


def set_admin(user_id, enabled=True):
    execute(
        "UPDATE users SET is_admin = :enabled WHERE id = :user_id",
        enabled=enabled,
        user_id=user_id,
    )


def run_cli(*args):
    env = os.environ.copy()
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def insert_clip(
    author_id,
    *,
    clip_id=None,
    title="Test clip",
    source_type="anime",
    original_lang="ja",
    target_lang="en",
    duration_ms=1200,
    status="ready",
    error_message=None,
    is_public=False,
    sha256=None,
    source_key=None,
    video_key=None,
    background_audio_key=None,
    vocals_audio_key=None,
    thumbnail_key=None,
    created_at=None,
    is_hidden=None,
    is_deleting=None,
):
    clip_id = clip_id or uuid.uuid4()
    values = {
        "id": clip_id,
        "author_id": author_id,
        "title": title,
        "source_type": source_type,
        "original_lang": original_lang,
        "target_lang": target_lang,
        "duration_ms": duration_ms,
        "status": status,
        "error_message": error_message,
        "is_public": is_public,
        "sha256": sha256,
        "source_key": source_key or f"raw/clips/{clip_id}/{uuid.uuid4()}.mp4",
        "video_key": video_key,
        "background_audio_key": background_audio_key,
        "vocals_audio_key": vocals_audio_key,
        "thumbnail_key": thumbnail_key,
        "created_at": created_at or datetime.now(UTC),
    }
    columns = list(values)
    if is_hidden is not None:
        values["is_hidden"] = is_hidden
        columns.append("is_hidden")
    if is_deleting is not None:
        values["is_deleting"] = is_deleting
        columns.append("is_deleting")
    column_list = ", ".join(columns)
    placeholders = ", ".join(f":{column}" for column in columns)
    execute(
        f"INSERT INTO clips ({column_list}) VALUES ({placeholders})",
        **values,
    )
    return clip_id


def insert_segment(clip_id, *, order_index=0, speaker_label=None):
    segment_id = uuid.uuid4()
    execute(
        "INSERT INTO clip_segments "
        "(id, clip_id, order_index, source_start_ms, source_end_ms, start_ms, end_ms, "
        "speaker_label, original_text) "
        "VALUES (:id, :clip_id, :order_index, 0, 1000, 0, 1000, :speaker_label, 'line')",
        id=segment_id,
        clip_id=clip_id,
        order_index=order_index,
        speaker_label=speaker_label,
    )
    return segment_id


def insert_translation(segment_id, *, lang_code="en", translated_text="translated"):
    translation_id = uuid.uuid4()
    execute(
        "INSERT INTO clip_translations (id, segment_id, lang_code, translated_text) "
        "VALUES (:id, :segment_id, :lang_code, :translated_text)",
        id=translation_id,
        segment_id=segment_id,
        lang_code=lang_code,
        translated_text=translated_text,
    )
    return translation_id


def insert_session(
    clip_id,
    user_id,
    *,
    session_id=None,
    status="ready",
    is_public=True,
    target_lang="en",
    selected_role=None,
    sync_mode="timed",
    result_video_key=None,
    created_at=None,
    is_hidden=None,
    is_deleting=None,
):
    session_id = session_id or uuid.uuid4()
    values = {
        "id": session_id,
        "clip_id": clip_id,
        "user_id": user_id,
        "target_lang": target_lang,
        "selected_role": selected_role,
        "sync_mode": sync_mode,
        "status": status,
        "result_video_key": result_video_key,
        "is_public": is_public,
        "created_at": created_at or datetime.now(UTC),
    }
    columns = list(values)
    if is_hidden is not None:
        values["is_hidden"] = is_hidden
        columns.append("is_hidden")
    if is_deleting is not None:
        values["is_deleting"] = is_deleting
        columns.append("is_deleting")
    column_list = ", ".join(columns)
    placeholders = ", ".join(f":{column}" for column in columns)
    execute(
        f"INSERT INTO dub_sessions ({column_list}) VALUES ({placeholders})",
        **values,
    )
    return session_id


def insert_take(session_id, clip_id, segment_id, audio_key):
    take_id = uuid.uuid4()
    execute(
        "INSERT INTO dub_takes (id, session_id, clip_id, segment_id, audio_key) "
        "VALUES (:id, :session_id, :clip_id, :segment_id, :audio_key)",
        id=take_id,
        session_id=session_id,
        clip_id=clip_id,
        segment_id=segment_id,
        audio_key=audio_key,
    )
    return take_id


def insert_reservation(user_id, *, clip_id=None, created_at=None):
    execute(
        "INSERT INTO clip_upload_reservations (user_id, clip_id, created_at) "
        "VALUES (:user_id, :clip_id, :created_at)",
        user_id=user_id,
        clip_id=clip_id,
        created_at=created_at or datetime.now(UTC),
    )


def put_object(storage, key, body=b"test-object", content_type="application/octet-stream"):
    storage.client.put_object(
        Bucket=storage.bucket,
        Key=key,
        Body=body,
        ContentType=content_type,
    )


def object_exists(storage, key):
    try:
        storage.head_object(key)
        return True
    except ClientError:
        return False


def assert_presigned_get(url, expiry=3600):
    from urllib.parse import parse_qs, urlparse

    query = parse_qs(urlparse(url).query)
    assert query.get("X-Amz-Expires") == [str(expiry)]
    assert query.get("X-Amz-Signature")
    return query


def cleanup_prefix(prefix):
    storage = S3Storage.from_environment()
    engine = _engine()
    try:
        with engine.connect() as connection:
            exists = {
                table: bool(
                    connection.execute(
                        text("SELECT to_regclass(:name) IS NOT NULL"), {"name": table}
                    ).scalar_one()
                )
                for table in (
                    "users",
                    "clips",
                    "clip_segments",
                    "clip_translations",
                    "dub_sessions",
                    "dub_takes",
                    "clip_upload_reservations",
                    "complaints",
                    "admin_audit_log",
                )
            }
            params = {"pattern": f"{prefix}-%"}
            keys = set()
            if exists["clips"]:
                for row in connection.execute(
                    text(
                        "SELECT source_key, video_key, background_audio_key, "
                        "vocals_audio_key, thumbnail_key FROM clips WHERE author_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern)"
                    ),
                    params,
                ).mappings():
                    keys.update(value for value in row.values() if value)
            if exists["dub_sessions"]:
                for row in connection.execute(
                    text(
                        "SELECT result_video_key FROM dub_sessions WHERE user_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern) OR clip_id IN "
                        "(SELECT id FROM clips WHERE author_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern))"
                    ),
                    params,
                ).mappings():
                    keys.update(value for value in row.values() if value)
            if exists["dub_takes"]:
                for row in connection.execute(
                    text(
                        "SELECT audio_key FROM dub_takes WHERE session_id IN "
                        "(SELECT id FROM dub_sessions WHERE user_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern) OR clip_id IN "
                        "(SELECT id FROM clips WHERE author_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern)))"
                    ),
                    params,
                ).mappings():
                    keys.update(value for value in row.values() if value)

        for key in keys:
            try:
                storage.delete_object(key)
            except Exception:
                pass

        with engine.begin() as connection:
            clip_ids = (
                "(SELECT id FROM clips WHERE author_id IN "
                "(SELECT id FROM users WHERE email LIKE :pattern))"
            )
            session_ids = (
                "(SELECT id FROM dub_sessions WHERE user_id IN "
                "(SELECT id FROM users WHERE email LIKE :pattern) OR clip_id IN "
                f"{clip_ids})"
            )
            if exists["admin_audit_log"]:
                connection.execute(
                    text(
                        "DELETE FROM admin_audit_log WHERE admin_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern) "
                        f"OR target_id IN {clip_ids} OR target_id IN {session_ids} "
                        "OR target_id IN (SELECT id FROM complaints WHERE reporter_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern) "
                        "OR target_id IN " + clip_ids + " OR target_id IN " + session_ids + ")"
                    ),
                    params,
                )
            if exists["complaints"]:
                connection.execute(
                    text(
                        "DELETE FROM complaints WHERE reporter_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern) "
                        "OR closed_by_admin_id IN (SELECT id FROM users WHERE email LIKE :pattern) "
                        f"OR target_id IN {clip_ids} OR target_id IN {session_ids}"
                    ),
                    params,
                )
            if exists["dub_takes"]:
                connection.execute(
                    text(
                        f"DELETE FROM dub_takes WHERE session_id IN {session_ids} "
                        f"OR clip_id IN {clip_ids}"
                    ),
                    params,
                )
            if exists["dub_sessions"]:
                connection.execute(
                    text(f"DELETE FROM dub_sessions WHERE id IN {session_ids}"),
                    params,
                )
            if exists["clip_translations"] and exists["clip_segments"]:
                connection.execute(
                    text(
                        "DELETE FROM clip_translations WHERE segment_id IN "
                        f"(SELECT id FROM clip_segments WHERE clip_id IN {clip_ids})"
                    ),
                    params,
                )
            if exists["clip_segments"]:
                connection.execute(
                    text(f"DELETE FROM clip_segments WHERE clip_id IN {clip_ids}"),
                    params,
                )
            if exists["clips"]:
                connection.execute(
                    text(f"DELETE FROM clips WHERE id IN {clip_ids}"),
                    params,
                )
            if exists["clip_upload_reservations"]:
                connection.execute(
                    text(
                        "DELETE FROM clip_upload_reservations WHERE user_id IN "
                        "(SELECT id FROM users WHERE email LIKE :pattern)"
                    ),
                    params,
                )
            if exists["users"]:
                connection.execute(
                    text("DELETE FROM users WHERE email LIKE :pattern"), params
                )
    finally:
        engine.dispose()


def fixture_migration():
    upgrade_database()


@pytest.fixture
def t12_prefix():
    prefix = f"t12-{uuid.uuid4().hex}"
    yield prefix
    cleanup_prefix(prefix)


def fetch_object_via_url(url):
    return httpx.get(url, timeout=20)
