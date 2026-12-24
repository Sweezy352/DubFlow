import math
import os
import secrets
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from alembic.config import Config
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import create_engine, text

from alembic import command
from app.celery_app import celery_app
from app.main import app
from app.services.s3 import S3Storage

pytestmark = pytest.mark.integration

BACKEND_ROOT = Path(__file__).parents[2]
ALEMBIC_CONFIG = BACKEND_ROOT / "alembic.ini"
MB = 1024 * 1024
MULTIPART_THRESHOLD = 100 * MB
PART_SIZE = 8 * MB
HASH_A = "a" * 64
HASH_B = "b" * 64


@pytest.fixture(scope="module")
def upload_test_prefix():
    engine = create_engine(os.environ["DATABASE_URL"])
    config = Config(str(ALEMBIC_CONFIG))
    command.upgrade(config, "head")
    prefix = f"t11-{uuid.uuid4().hex}"
    yield prefix
    storage = S3Storage.from_environment()
    with engine.begin() as connection:
        rows = connection.execute(
            text(
                "SELECT c.id, c.source_key FROM clips c "
                "JOIN users u ON u.id = c.author_id WHERE u.email LIKE :prefix"
            ),
            {"prefix": f"{prefix}-%"},
        ).all()
        for row in rows:
            _cleanup_object(storage, row.source_key)
        connection.execute(
            text(
                "DELETE FROM clips WHERE author_id IN "
                "(SELECT id FROM users WHERE email LIKE :prefix)"
            ),
            {"prefix": f"{prefix}-%"},
        )
        connection.execute(
            text("DELETE FROM users WHERE email LIKE :prefix"),
            {"prefix": f"{prefix}-%"},
        )
    engine.dispose()


@pytest.fixture(scope="module")
def storage():
    return S3Storage.from_environment()


class QueueSnapshot:
    def __init__(self):
        self.redis = Redis.from_url(os.environ["REDIS_URL"])
        self.queue = celery_app.conf.task_default_queue
        self.initial = self.redis.llen(self.queue)

    @property
    def delta(self):
        return self.redis.llen(self.queue) - self.initial

    def restore(self):
        if self.initial == 0:
            self.redis.delete(self.queue)
        else:
            self.redis.ltrim(self.queue, 0, self.initial - 1)
        self.redis.close()


@pytest.fixture
def queue_snapshot():
    snapshot = QueueSnapshot()
    try:
        yield snapshot
    finally:
        snapshot.restore()


@pytest.fixture
def client():
    with _new_test_client() as test_client:
        yield test_client


def _new_test_client():
    address = "127." + ".".join(str(secrets.randbelow(256)) for _ in range(3))
    return TestClient(app, client=(address, 12345))


def _register(test_client, prefix, name):
    credentials = {
        "username": f"{name}-{prefix}",
        "email": f"{prefix}-{name}@example.test",
        "password": "a-test-password",
    }
    response = test_client.post("/api/auth/register", json=credentials)
    assert response.status_code == 201, response.text
    return response.json()


def _csrf_headers(test_client):
    return {"X-CSRF-Token": test_client.cookies.get("csrf_token")}


def _upload_payload(**overrides):
    payload = {
        "filename": "sample.mp4",
        "content_type": "video/mp4",
        "file_size": 4,
        "sha256": HASH_A,
        "title": "Sample clip",
        "source_type": "anime",
        "original_lang": "ja",
        "target_lang": "en",
        "is_public": False,
    }
    payload.update(overrides)
    return payload


def _upload_url(test_client, payload):
    return test_client.post(
        "/api/clips/upload-url", json=payload, headers=_csrf_headers(test_client)
    )


def _complete(test_client, clip_id, payload=None):
    kwargs = {"headers": _csrf_headers(test_client)}
    if payload is not None:
        kwargs["json"] = payload
    return test_client.post(f"/api/clips/{clip_id}/complete", **kwargs)


def _assert_problem(response, status):
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"] == "about:blank"
    assert body["title"]
    assert body["status"] == status
    assert isinstance(body["detail"], str) and body["detail"]
    assert isinstance(body["instance"], str) and body["instance"]
    return body


def _cleanup_object(storage, key):
    try:
        uploads = storage.client.list_multipart_uploads(Bucket=storage.bucket, Prefix=key).get(
            "Uploads", []
        )
        for upload in uploads:
            if upload.get("Key") != key:
                continue
            try:
                storage.abort_multipart_upload(key, upload["UploadId"])
            except ClientError:
                pass
    except ClientError:
        pass
    try:
        storage.delete_object(key)
    except ClientError:
        pass


def _db_clip(clip_id):
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect() as connection:
            row = (
                connection.execute(
                    text(
                        "SELECT id, author_id, title, status, source_key, sha256, is_public, "
                        "source_size_bytes, source_content_type, duration_ms, error_message "
                        "FROM clips WHERE id = :id"
                    ),
                    {"id": clip_id},
                )
                .mappings()
                .one()
            )
            return dict(row)
    finally:
        engine.dispose()


def _db_clip_count(user_id, day_start=None):
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect() as connection:
            if day_start is None:
                return connection.execute(
                    text("SELECT count(*) FROM clips WHERE author_id = :user_id"),
                    {"user_id": user_id},
                ).scalar_one()
            end = day_start + timedelta(days=1)
            return connection.execute(
                text(
                    "SELECT count(*) FROM clips WHERE author_id = :user_id "
                    "AND created_at >= :start AND created_at < :end"
                ),
                {"user_id": user_id, "start": day_start, "end": end},
            ).scalar_one()
    finally:
        engine.dispose()


def _insert_clip(
    author_id,
    *,
    status="ready",
    is_public=False,
    sha256=None,
    title="Seed clip",
    created_at=None,
    source_key=None,
):
    clip_id = uuid.uuid4()
    key = source_key or f"raw/clips/{clip_id}/{uuid.uuid4()}.mp4"
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO clips "
                    "(id, author_id, title, source_type, original_lang, target_lang, "
                    "status, is_public, sha256, source_key, created_at) "
                    "VALUES (:id, :author_id, :title, 'anime', 'ja', 'en', :status, "
                    ":is_public, :sha256, :source_key, :created_at)"
                ),
                {
                    "id": clip_id,
                    "author_id": author_id,
                    "title": title,
                    "status": status,
                    "is_public": is_public,
                    "sha256": sha256,
                    "source_key": key,
                    "created_at": created_at or datetime.now(UTC),
                },
            )
    finally:
        engine.dispose()
    return clip_id, key


def test_upload_url_requires_auth_and_csrf_and_rejects_malformed_requests(
    client, upload_test_prefix
):
    payload = _upload_payload()
    _assert_problem(client.post("/api/clips/upload-url", json=payload), 401)

    user = _register(client, upload_test_prefix, "validation")
    assert client.post("/api/clips/upload-url", json=payload).status_code == 403

    invalid_payloads = [
        {**payload, "unexpected": True},
        _upload_payload(filename="clip.avi", content_type="video/x-msvideo"),
        _upload_payload(filename="clip.mp4", content_type="video/webm"),
        _upload_payload(filename="clip.mp4", content_type="video/mp4; codecs=avc1"),
        _upload_payload(filename="../clip.mp4"),
        _upload_payload(filename=".mp4"),
        _upload_payload(filename=" "),
        _upload_payload(sha256="z" * 64),
        _upload_payload(sha256="abc"),
        _upload_payload(source_type="book"),
        _upload_payload(original_lang="fr"),
        _upload_payload(target_lang="ja"),
        _upload_payload(file_size=0),
        _upload_payload(file_size=-1),
        _upload_payload(file_size=1024**3 + 1),
        _upload_payload(file_size=True),
        _upload_payload(title="   "),
        _upload_payload(is_public="false"),
    ]
    for invalid in invalid_payloads:
        response = _upload_url(client, invalid)
        _assert_problem(response, 422)

    raw_body = client.post(
        "/api/clips/upload-url",
        content=b"not json media",
        headers={
            "Content-Type": "video/mp4",
            **_csrf_headers(client),
        },
    )
    _assert_problem(raw_body, 422)
    assert _db_clip_count(user["id"]) == 0


def test_single_upload_direct_to_garage_and_complete_idempotent(
    client, upload_test_prefix, queue_snapshot
):
    user = _register(client, upload_test_prefix, "single")
    payload = _upload_payload(sha256=HASH_B)
    response = _upload_url(client, payload)
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == {"clip", "upload", "dedup_suggestion"}
    assert body["dedup_suggestion"] is None
    assert body["clip"]["status"] == "uploading"
    assert body["clip"]["duration_ms"] is None
    assert body["clip"]["error_message"] is None
    assert set(body["clip"]) == {"id", "title", "status", "duration_ms", "error_message"}
    assert "source_key" not in response.text
    upload = body["upload"]
    assert upload["kind"] == "single"
    assert upload["content_type"] == "video/mp4"
    assert upload["expires_in"] == 900
    query = parse_qs(urlparse(upload["url"]).query)
    assert query["X-Amz-Expires"] == ["900"]
    assert any("content-type" in value.lower() for value in query.get("X-Amz-SignedHeaders", []))

    clip = _db_clip(body["clip"]["id"])
    assert str(clip["author_id"]) == user["id"]
    assert clip["status"] == "uploading"
    assert clip["sha256"] is None
    assert clip["source_size_bytes"] == 4
    assert clip["source_content_type"] == "video/mp4"
    assert clip["source_key"].startswith(f"raw/clips/{body['clip']['id']}/")
    assert clip["source_key"].endswith(".mp4")
    assert "sample.mp4" not in clip["source_key"]

    direct_upload = httpx.put(
        upload["url"], content=b"data", headers={"Content-Type": "video/mp4"}, timeout=20
    )
    assert direct_upload.status_code == 200

    completed = _complete(client, body["clip"]["id"])
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "processing"
    assert queue_snapshot.delta == 1
    assert _db_clip(body["clip"]["id"])["status"] == "processing"

    repeated = _complete(client, body["clip"]["id"])
    assert repeated.status_code == 200
    assert repeated.json()["status"] == "processing"
    assert queue_snapshot.delta == 1

    status_response = client.get(f"/api/clips/{body['clip']['id']}")
    assert status_response.status_code == 200
    assert status_response.json()["status"] == "processing"
    assert "source_key" not in status_response.text


def test_multipart_upload_url_and_invalid_completions(
    client, upload_test_prefix, storage, queue_snapshot
):
    _register(client, upload_test_prefix, "multipart-invalid")
    file_size = MULTIPART_THRESHOLD + 1
    response = _upload_url(client, _upload_payload(file_size=file_size, sha256=HASH_A))
    assert response.status_code == 201, response.text
    body = response.json()
    clip_id = body["clip"]["id"]
    upload = body["upload"]
    assert upload["kind"] == "multipart"
    assert upload["content_type"] == "video/mp4"
    assert upload["part_size"] == PART_SIZE
    assert upload["part_count"] == math.ceil(file_size / PART_SIZE) == 13
    assert upload["expires_in"] == 900
    assert len(upload["parts"]) == 13
    assert [part["part_number"] for part in upload["parts"]] == list(range(1, 14))
    for part in upload["parts"]:
        query = parse_qs(urlparse(part["url"]).query)
        assert query["X-Amz-Expires"] == ["900"]
        assert query["partNumber"] == [str(part["part_number"])]
        assert query["uploadId"] == [upload["upload_id"]]
        assert "sample.mp4" not in part["url"]

    clip = _db_clip(clip_id)
    source_key = clip["source_key"]
    upload_id = upload["upload_id"]
    try:
        assert clip["source_size_bytes"] == file_size
        assert clip["source_content_type"] == "video/mp4"
        assert clip["source_key"].startswith(f"raw/clips/{clip_id}/")

        missing_body = client.post(f"/api/clips/{clip_id}/complete", headers=_csrf_headers(client))
        _assert_problem(missing_body, 422)

        parts = [{"part_number": n, "etag": f'"etag-{n}"'} for n in range(1, 14)]
        invalid_completions = [
            {"parts": parts},
            {"upload_id": upload_id},
            {"upload_id": upload_id, "parts": []},
            {"upload_id": upload_id, "parts": parts[:-1]},
            {
                "upload_id": upload_id,
                "parts": [*parts[:-2], parts[-1], parts[-2]],
            },
            {
                "upload_id": upload_id,
                "parts": [parts[0], parts[0], *parts[2:]],
            },
            {
                "upload_id": upload_id,
                "parts": [*parts, {"part_number": 14, "etag": '"etag-14"'}],
            },
        ]
        for invalid in invalid_completions:
            _assert_problem(_complete(client, clip_id, invalid), 422)

        _assert_problem(
            _complete(client, clip_id, {"upload_id": "wrong-upload-id", "parts": parts}), 409
        )
        _assert_problem(_complete(client, clip_id, {"upload_id": upload_id, "parts": parts}), 409)
        assert _db_clip(clip_id)["status"] == "uploading"
        assert queue_snapshot.delta == 0
    finally:
        try:
            storage.client.abort_multipart_upload(
                Bucket=storage.bucket, Key=source_key, UploadId=upload_id
            )
        except ClientError:
            pass


def test_multipart_completion_validates_head_and_enqueues_once(
    client, upload_test_prefix, queue_snapshot
):
    _register(client, upload_test_prefix, "multipart-success")
    file_size = MULTIPART_THRESHOLD + 1
    response = _upload_url(client, _upload_payload(file_size=file_size, sha256=HASH_B))
    assert response.status_code == 201, response.text
    body = response.json()
    clip_id = body["clip"]["id"]
    upload = body["upload"]
    assert upload["kind"] == "multipart"

    full_part = b"a" * PART_SIZE
    last_part_size = file_size - (upload["part_count"] - 1) * PART_SIZE
    last_part = b"b" * last_part_size
    parts = []
    for item in upload["parts"]:
        part_number = item["part_number"]
        content = last_part if part_number == upload["part_count"] else full_part
        part_response = httpx.put(item["url"], content=content, timeout=60)
        assert part_response.status_code == 200, part_response.text
        parts.append(
            {
                "part_number": part_number,
                "etag": part_response.headers["etag"],
            }
        )

    completion_payload = {"upload_id": upload["upload_id"], "parts": parts}
    completed = _complete(client, clip_id, completion_payload)
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "processing"
    assert queue_snapshot.delta == 1
    assert _db_clip(clip_id)["status"] == "processing"

    repeated = _complete(client, clip_id, completion_payload)
    assert repeated.status_code == 200
    assert repeated.json()["status"] == "processing"
    assert queue_snapshot.delta == 1


def _concurrent_complete(client, clip_id):
    cookies = {
        "access_token": client.cookies.get("access_token"),
        "csrf_token": client.cookies.get("csrf_token"),
    }
    headers = {"X-CSRF-Token": cookies["csrf_token"]}
    barrier = threading.Barrier(4)

    def run():
        thread_client = TestClient(app)
        thread_client.cookies.set("access_token", cookies["access_token"])
        thread_client.cookies.set("csrf_token", cookies["csrf_token"])
        barrier.wait(timeout=10)
        response = thread_client.post(f"/api/clips/{clip_id}/complete", headers=headers)
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: run(), range(4)))
    return results


def test_concurrent_complete_enqueues_exactly_one_task(client, upload_test_prefix, queue_snapshot):
    _register(client, upload_test_prefix, "concurrent-complete")
    response = _upload_url(client, _upload_payload(sha256=HASH_A))
    assert response.status_code == 201
    body = response.json()
    upload = body["upload"]
    uploaded = httpx.put(
        upload["url"], content=b"data", headers={"Content-Type": "video/mp4"}, timeout=20
    )
    assert uploaded.status_code == 200

    results = _concurrent_complete(client, body["clip"]["id"])
    assert [status for status, _ in results] == [200, 200, 200, 200]
    assert {payload["status"] for _, payload in results} == {"processing"}
    assert queue_snapshot.delta == 1
    assert _db_clip(body["clip"]["id"])["status"] == "processing"


def test_complete_requires_ownership_csrf_and_consistent_not_found(
    client, upload_test_prefix, queue_snapshot
):
    _register(client, upload_test_prefix, "complete-owner")
    response = _upload_url(client, _upload_payload(sha256=HASH_A))
    assert response.status_code == 201
    clip_id = response.json()["clip"]["id"]

    guest = _new_test_client()
    _assert_problem(
        guest.post(f"/api/clips/{clip_id}/complete"),
        401,
    )
    guest.close()

    _assert_problem(
        client.post(f"/api/clips/{clip_id}/complete"),
        403,
    )
    _assert_problem(
        client.post(
            f"/api/clips/{clip_id}/complete",
            headers={"X-CSRF-Token": "attacker-controlled"},
        ),
        403,
    )

    with _new_test_client() as other:
        _register(other, upload_test_prefix, "complete-other")
        foreign = _complete(other, clip_id)
        foreign_body = _assert_problem(foreign, 404)
        missing = _complete(other, uuid.uuid4())
        missing_body = _assert_problem(missing, 404)
        assert (foreign_body["status"], foreign_body["title"], foreign_body["detail"]) == (
            missing_body["status"],
            missing_body["title"],
            missing_body["detail"],
        )
    assert _db_clip(clip_id)["status"] == "uploading"
    assert queue_snapshot.delta == 0


def test_complete_missing_and_mismatched_objects_are_rejected_and_deleted(
    client, upload_test_prefix, storage, queue_snapshot
):
    _register(client, upload_test_prefix, "mismatch")
    response = _upload_url(client, _upload_payload(file_size=8, sha256=HASH_A))
    assert response.status_code == 201
    clip_id = response.json()["clip"]["id"]
    clip = _db_clip(clip_id)
    assert clip["source_key"]

    _assert_problem(_complete(client, clip_id), 409)
    assert queue_snapshot.delta == 0
    assert _db_clip(clip_id)["status"] == "uploading"

    storage.client.put_object(
        Bucket=storage.bucket,
        Key=clip["source_key"],
        Body=b"1234",
        ContentType="video/mp4",
    )
    _assert_problem(_complete(client, clip_id), 409)
    with pytest.raises(ClientError):
        storage.head_object(clip["source_key"])
    assert queue_snapshot.delta == 0
    assert _db_clip(clip_id)["status"] == "uploading"

    response = _upload_url(client, _upload_payload(file_size=4, sha256=HASH_B))
    assert response.status_code == 201
    second_clip_id = response.json()["clip"]["id"]
    second_key = _db_clip(second_clip_id)["source_key"]
    storage.client.put_object(
        Bucket=storage.bucket,
        Key=second_key,
        Body=b"1234",
        ContentType="video/webm",
    )
    _assert_problem(_complete(client, second_clip_id), 409)
    with pytest.raises(ClientError):
        storage.head_object(second_key)
    assert queue_snapshot.delta == 0
    assert _db_clip(second_clip_id)["status"] == "uploading"


def test_queue_and_storage_failures_do_not_leave_processing_without_task(
    client, upload_test_prefix, storage, queue_snapshot, monkeypatch
):
    _register(client, upload_test_prefix, "failures")
    response = _upload_url(client, _upload_payload(sha256=HASH_A))
    assert response.status_code == 201
    body = response.json()
    clip_id = body["clip"]["id"]
    uploaded = httpx.put(
        body["upload"]["url"],
        content=b"data",
        headers={"Content-Type": "video/mp4"},
        timeout=20,
    )
    assert uploaded.status_code == 200

    from app.workers import tasks as worker_tasks

    original_enqueue = worker_tasks.enqueue_clip_processing
    monkeypatch.setattr(
        worker_tasks,
        "enqueue_clip_processing",
        lambda _: (_ for _ in ()).throw(RuntimeError("queue unavailable")),
    )
    _assert_problem(_complete(client, clip_id), 503)
    assert _db_clip(clip_id)["status"] == "uploading"
    assert queue_snapshot.delta == 0
    monkeypatch.setattr(worker_tasks, "enqueue_clip_processing", original_enqueue)

    completed = _complete(client, clip_id)
    assert completed.status_code == 200
    assert completed.json()["status"] == "processing"
    assert queue_snapshot.delta == 1

    response = _upload_url(client, _upload_payload(sha256=HASH_B))
    assert response.status_code == 201
    second = response.json()
    uploaded = httpx.put(
        second["upload"]["url"],
        content=b"data",
        headers={"Content-Type": "video/mp4"},
        timeout=20,
    )
    assert uploaded.status_code == 200
    original_head = app.state.storage.head_object
    monkeypatch.setattr(
        app.state.storage,
        "head_object",
        lambda _: (_ for _ in ()).throw(RuntimeError("storage unavailable")),
    )
    _assert_problem(_complete(client, second["clip"]["id"]), 503)
    assert _db_clip(second["clip"]["id"])["status"] == "uploading"
    assert queue_snapshot.delta == 1
    monkeypatch.setattr(app.state.storage, "head_object", original_head)
    completed = _complete(client, second["clip"]["id"])
    assert completed.status_code == 200
    assert completed.json()["status"] == "processing"
    assert queue_snapshot.delta == 2


def test_multipart_storage_initialization_failure_does_not_create_clip(
    client, upload_test_prefix, queue_snapshot, monkeypatch
):
    _register(client, upload_test_prefix, "storage-fail")
    original = app.state.storage.create_multipart_upload
    monkeypatch.setattr(
        app.state.storage,
        "create_multipart_upload",
        lambda *_: (_ for _ in ()).throw(RuntimeError("garage unavailable")),
    )
    response = _upload_url(
        client,
        _upload_payload(file_size=MULTIPART_THRESHOLD + 1, sha256=HASH_A),
    )
    _assert_problem(response, 503)
    assert queue_snapshot.delta == 0
    monkeypatch.setattr(app.state.storage, "create_multipart_upload", original)
    created = _upload_url(client, _upload_payload(sha256=HASH_B))
    assert created.status_code == 201


def test_quota_counts_reservations_only_and_resets_on_utc_day(
    client, upload_test_prefix, queue_snapshot
):
    owner = _register(client, upload_test_prefix, "quota-owner")
    with _new_test_client() as other:
        other_user = _register(other, upload_test_prefix, "quota-seed")
        public_clip_id, _ = _insert_clip(
            other_user["id"],
            status="ready",
            is_public=True,
            sha256=HASH_A,
            title="Public duplicate",
        )

    suggestion = _upload_url(client, _upload_payload(sha256=HASH_A))
    assert suggestion.status_code == 200
    assert suggestion.json() == {
        "clip": None,
        "upload": None,
        "dedup_suggestion": {
            "id": str(public_clip_id),
            "title": "Public duplicate",
            "status": "ready",
        },
    }
    assert _db_clip_count(owner["id"]) == 0

    for index in range(10):
        response = _upload_url(client, _upload_payload(sha256=f"{index + 1:064x}"))
        assert response.status_code == 201, response.text
    _assert_problem(_upload_url(client, _upload_payload(sha256="f" * 64)), 429)
    assert "retry-after" in _upload_url(client, _upload_payload(sha256="e" * 64)).headers

    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(seconds=1)
    with _new_test_client() as second_client:
        second = _register(second_client, upload_test_prefix, "quota-day")
        for index in range(10):
            _insert_clip(
                second["id"],
                status="ready",
                is_public=False,
                sha256=f"{index + 1:064x}",
                created_at=yesterday,
            )
        assert _upload_url(second_client, _upload_payload(sha256="d" * 64)).status_code == 201
        for index in range(9):
            assert (
                _upload_url(
                    second_client,
                    _upload_payload(sha256=f"{index + 20:064x}"),
                ).status_code
                == 201
            )
        _assert_problem(_upload_url(second_client, _upload_payload(sha256="c" * 64)), 429)


def test_concurrent_reservations_cannot_exceed_quota(client, upload_test_prefix, queue_snapshot):
    owner = _register(client, upload_test_prefix, "quota-concurrent")
    for index in range(9):
        _insert_clip(
            owner["id"],
            status="ready",
            is_public=False,
            sha256=f"{index + 1:064x}",
        )
    cookies = {
        "access_token": client.cookies.get("access_token"),
        "csrf_token": client.cookies.get("csrf_token"),
    }
    headers = {"X-CSRF-Token": cookies["csrf_token"]}
    barrier = threading.Barrier(5)

    def run(index):
        thread_client = TestClient(app)
        thread_client.cookies.set("access_token", cookies["access_token"])
        thread_client.cookies.set("csrf_token", cookies["csrf_token"])
        barrier.wait(timeout=10)
        response = thread_client.post(
            "/api/clips/upload-url",
            json=_upload_payload(sha256=f"{index + 100:064x}"),
            headers=headers,
        )
        return response.status_code, response.headers.get("content-type", "")

    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(run, range(5)))
    assert sorted(status for status, _ in results) == [201, 429, 429, 429, 429]
    assert all(
        media_type.startswith("application/problem+json")
        for status, media_type in results
        if status == 429
    )
    assert _db_clip_count(owner["id"]) == 10


def test_dedup_only_suggests_own_or_public_ready_clips_and_hash_is_hint(
    client, upload_test_prefix, queue_snapshot
):
    owner = _register(client, upload_test_prefix, "dedup-owner")
    with _new_test_client() as other:
        other_user = _register(other, upload_test_prefix, "dedup-other")
        own_hash = "1" * 64
        public_hash = "2" * 64
        private_hash = "3" * 64
        own_clip_id, _ = _insert_clip(
            owner["id"],
            status="ready",
            is_public=False,
            sha256=own_hash,
            title="Own ready",
        )
        public_clip_id, _ = _insert_clip(
            other_user["id"],
            status="ready",
            is_public=True,
            sha256=public_hash,
            title="Public ready",
        )
        private_clip_id, _ = _insert_clip(
            other_user["id"],
            status="ready",
            is_public=False,
            sha256=private_hash,
            title="Hidden private title",
        )

    own = _upload_url(client, _upload_payload(sha256=own_hash))
    assert own.status_code == 200
    assert own.json()["dedup_suggestion"] == {
        "id": str(own_clip_id),
        "title": "Own ready",
        "status": "ready",
    }
    public = _upload_url(client, _upload_payload(sha256=public_hash))
    assert public.status_code == 200
    assert public.json()["dedup_suggestion"]["id"] == str(public_clip_id)

    before = _db_clip_count(owner["id"])
    hidden = _upload_url(client, _upload_payload(sha256=private_hash))
    assert hidden.status_code == 201
    hidden_body = hidden.json()
    assert hidden_body["dedup_suggestion"] is None
    assert hidden_body["clip"]["status"] == "uploading"
    assert str(private_clip_id) not in hidden.text
    assert "Hidden private title" not in hidden.text
    assert _db_clip_count(owner["id"]) == before + 1
    assert _db_clip(hidden_body["clip"]["id"])["sha256"] is None

    forced = _upload_url(client, _upload_payload(sha256=own_hash, force_upload=True))
    assert forced.status_code == 201
    assert forced.json()["upload"]["kind"] == "single"
    assert forced.json()["dedup_suggestion"]["id"] == str(own_clip_id)


def test_clip_status_visibility_contract(client, upload_test_prefix):
    owner = _register(client, upload_test_prefix, "visibility-owner")
    with _new_test_client() as other:
        other_user = _register(other, upload_test_prefix, "visibility-other")
        private_processing, _ = _insert_clip(
            owner["id"], status="processing", is_public=False, title="Owner private"
        )
        public_non_ready, _ = _insert_clip(
            owner["id"], status="processing", is_public=True, title="Public not ready"
        )
        public_ready, _ = _insert_clip(
            other_user["id"], status="ready", is_public=True, title="Public ready"
        )
        private_ready, _ = _insert_clip(
            other_user["id"], status="ready", is_public=False, title="Foreign private"
        )

        owner_private = client.get(f"/api/clips/{private_processing}")
        assert owner_private.status_code == 200
        assert set(owner_private.json()) == {
            "id",
            "title",
            "status",
            "duration_ms",
            "error_message",
        }

        other_private = _assert_problem(other.get(f"/api/clips/{private_processing}"), 404)
        missing = _assert_problem(other.get(f"/api/clips/{uuid.uuid4()}"), 404)
        assert (other_private["status"], other_private["title"], other_private["detail"]) == (
            missing["status"],
            missing["title"],
            missing["detail"],
        )
        _assert_problem(other.get(f"/api/clips/{public_non_ready}"), 404)
        _assert_problem(client.get(f"/api/clips/{private_ready}"), 404)
        assert other.get(f"/api/clips/{private_ready}").status_code == 200
        assert other.get(f"/api/clips/{public_ready}").status_code == 200

    with _new_test_client() as guest:
        assert guest.get(f"/api/clips/{public_ready}").status_code == 200
        _assert_problem(guest.get(f"/api/clips/{private_processing}"), 404)
        _assert_problem(guest.get(f"/api/clips/{public_non_ready}"), 404)
        _assert_problem(guest.get(f"/api/clips/{private_ready}"), 404)
        _assert_problem(guest.get(f"/api/clips/{uuid.uuid4()}"), 404)
