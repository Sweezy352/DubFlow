from uuid import uuid4

import pytest
from t12_helpers import (
    assert_equivalent_not_found,
    assert_problem,
    cleanup_prefix,
    csrf_headers,
    execute,
    fetch_one,
    insert_clip,
    insert_segment,
    insert_session,
    insert_take,
    insert_translation,
    new_client,
    object_exists,
    put_object,
    register,
    upgrade_database,
)

from app.main import app

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def migrated_database():
    upgrade_database()


@pytest.fixture
def prefix():
    value = f"t12-{uuid4().hex}"
    yield value
    cleanup_prefix(value)


@pytest.fixture(scope="session")
def storage():
    from app.services.s3 import S3Storage

    return S3Storage.from_environment()


def _upload_payload(**overrides):
    payload = {
        "filename": "sample.mp4",
        "content_type": "video/mp4",
        "file_size": 4,
        "sha256": "a" * 64,
        "title": "Quota clip",
        "source_type": "anime",
        "original_lang": "ja",
        "target_lang": "en",
        "is_public": False,
    }
    payload.update(overrides)
    return payload


def test_dub_deletion_owner_only_removes_session_objects_and_takes(prefix, storage):
    with new_client() as clip_owner_client:
        clip_owner = register(clip_owner_client, prefix, "dub-clip-owner")
    with new_client() as dub_owner_client:
        dub_owner = register(dub_owner_client, prefix, "dub-owner")
    with new_client() as guest_client:
        pass

    clip = insert_clip(clip_owner["id"], status="ready", is_public=True)
    segment_one = insert_segment(clip, order_index=0)
    segment_two = insert_segment(clip, order_index=1)

    target_result = f"renders/{uuid4()}/final.mp4"
    target_take_one = f"takes/{uuid4()}/{uuid4()}.webm"
    target_take_two = f"takes/{uuid4()}/{uuid4()}.webm"
    other_result = f"renders/{uuid4()}/final.mp4"
    other_take = f"takes/{uuid4()}/{uuid4()}.webm"
    for key in (
        target_result,
        target_take_one,
        target_take_two,
        other_result,
        other_take,
    ):
        put_object(storage, key, b"audio")

    target_session = insert_session(
        clip,
        dub_owner["id"],
        status="ready",
        is_public=True,
        result_video_key=target_result,
    )
    insert_take(target_session, clip, segment_one, target_take_one)
    insert_take(target_session, clip, segment_two, target_take_two)
    other_session = insert_session(
        clip,
        clip_owner["id"],
        status="ready",
        is_public=True,
        result_video_key=other_result,
    )
    insert_take(other_session, clip, segment_one, other_take)

    assert_problem(guest_client.delete(f"/api/dub-sessions/{target_session}"), 401)
    assert_problem(
        dub_owner_client.delete(f"/api/dub-sessions/{target_session}"), 403
    )
    assert_problem(
        dub_owner_client.delete(
            f"/api/dub-sessions/{target_session}",
            headers={"X-CSRF-Token": "attacker-controlled"},
        ),
        403,
    )
    foreign = clip_owner_client.delete(
        f"/api/dub-sessions/{target_session}",
        headers=csrf_headers(clip_owner_client),
    )
    missing = clip_owner_client.delete(
        f"/api/dub-sessions/{uuid4()}",
        headers=csrf_headers(clip_owner_client),
    )
    assert_equivalent_not_found(foreign, missing)
    assert fetch_one(
        "SELECT id FROM dub_sessions WHERE id = :id", id=target_session
    )["id"] == target_session

    storage.delete_object(target_take_one)
    deleted = dub_owner_client.delete(
        f"/api/dub-sessions/{target_session}",
        headers=csrf_headers(dub_owner_client),
    )
    assert deleted.status_code == 204, deleted.text
    assert deleted.content == b""
    assert fetch_one(
        "SELECT count(*) AS count FROM dub_sessions WHERE id = :id",
        id=target_session,
    )["count"] == 0
    assert fetch_one(
        "SELECT count(*) AS count FROM dub_takes WHERE session_id = :id",
        id=target_session,
    )["count"] == 0
    assert fetch_one(
        "SELECT count(*) AS count FROM clips WHERE id = :id", id=clip
    )["count"] == 1
    assert fetch_one(
        "SELECT count(*) AS count FROM clip_segments WHERE clip_id = :id",
        id=clip,
    )["count"] == 2
    assert fetch_one(
        "SELECT count(*) AS count FROM dub_sessions WHERE id = :id",
        id=other_session,
    )["count"] == 1
    for key in (target_result, target_take_one, target_take_two):
        assert not object_exists(storage, key)
    assert object_exists(storage, other_result)
    assert object_exists(storage, other_take)

    retry = dub_owner_client.delete(
        f"/api/dub-sessions/{target_session}",
        headers=csrf_headers(dub_owner_client),
    )
    assert_equivalent_not_found(
        retry,
        dub_owner_client.delete(
            f"/api/dub-sessions/{uuid4()}",
            headers=csrf_headers(dub_owner_client),
        ),
    )


def test_dub_deletion_rejects_rendering_session(prefix, storage):
    with new_client() as client:
        user = register(client, prefix, "dub-rendering")
    clip = insert_clip(user["id"], status="ready", is_public=True)
    result_key = f"renders/{uuid4()}/final.mp4"
    put_object(storage, result_key)
    session = insert_session(
        clip, user["id"], status="rendering", result_video_key=result_key
    )

    response = client.delete(
        f"/api/dub-sessions/{session}", headers=csrf_headers(client)
    )
    assert_problem(response, 409)
    assert fetch_one(
        "SELECT status, is_deleting FROM dub_sessions WHERE id = :id", id=session
    ) == {"status": "rendering", "is_deleting": False}
    assert object_exists(storage, result_key)


def test_dub_deletion_storage_failure_marks_deleting_and_retry_completes(
    prefix, storage, monkeypatch
):
    with new_client() as client:
        user = register(client, prefix, "dub-failure")
        clip = insert_clip(user["id"], status="ready", is_public=True)
        segment = insert_segment(clip)
        result_key = f"renders/{uuid4()}/final.mp4"
        take_key = f"takes/{uuid4()}/{uuid4()}.webm"
        put_object(storage, result_key, b"result")
        put_object(storage, take_key, b"take")
        session = insert_session(
            clip, user["id"], status="ready", result_video_key=result_key
        )
        insert_take(session, clip, segment, take_key)

        original_delete = app.state.storage.delete_object
        calls = 0

        def failing_delete(key):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("storage unavailable")
            return original_delete(key)

        monkeypatch.setattr(app.state.storage, "delete_object", failing_delete)
        failed = client.delete(
            f"/api/dub-sessions/{session}", headers=csrf_headers(client)
        )
        assert_problem(failed, 503)
        assert calls == 2
        row = fetch_one(
            "SELECT is_deleting FROM dub_sessions WHERE id = :id", id=session
        )
        assert row["is_deleting"] is True
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_takes WHERE session_id = :id",
            id=session,
        )["count"] == 1
        remaining = [
            key for key in (result_key, take_key) if object_exists(storage, key)
        ]
        assert len(remaining) == 1

        monkeypatch.setattr(app.state.storage, "delete_object", original_delete)
        retried = client.delete(
            f"/api/dub-sessions/{session}", headers=csrf_headers(client)
        )
        assert retried.status_code == 204, retried.text
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_sessions WHERE id = :id",
            id=session,
        )["count"] == 0
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_takes WHERE session_id = :id",
            id=session,
        )["count"] == 0
        assert not object_exists(storage, result_key)
        assert not object_exists(storage, take_key)


def test_clip_deletion_with_foreign_dubs_only_unpublishes_and_preserves_all(
    prefix, storage
):
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "foreign-owner")
    with new_client() as foreign_client:
        foreign = register(foreign_client, prefix, "foreign-dub")

    source_key = f"raw/clips/{uuid4()}/source.mp4"
    video_key = f"processed/clips/{uuid4()}/video.mp4"
    thumb_key = f"processed/clips/{uuid4()}/thumb.jpg"
    own_result = f"renders/{uuid4()}/final.mp4"
    own_take = f"takes/{uuid4()}/{uuid4()}.webm"
    foreign_result = f"renders/{uuid4()}/final.mp4"
    foreign_take = f"takes/{uuid4()}/{uuid4()}.webm"
    keys = [
        source_key,
        video_key,
        thumb_key,
        own_result,
        own_take,
        foreign_result,
        foreign_take,
    ]
    for key in keys:
        put_object(storage, key)

    clip = insert_clip(
        owner["id"],
        status="ready",
        is_public=True,
        source_key=source_key,
        video_key=video_key,
        thumbnail_key=thumb_key,
    )
    segment = insert_segment(clip)
    own_session = insert_session(
        clip, owner["id"], status="ready", is_public=True, result_video_key=own_result
    )
    insert_take(own_session, clip, segment, own_take)
    foreign_session = insert_session(
        clip,
        foreign["id"],
        status="ready",
        is_public=True,
        result_video_key=foreign_result,
    )
    insert_take(foreign_session, clip, segment, foreign_take)

    assert_problem(owner_client.delete(f"/api/clips/{clip}"), 403)
    foreign_delete = foreign_client.delete(
        f"/api/clips/{clip}", headers=csrf_headers(foreign_client)
    )
    missing_delete = foreign_client.delete(
        f"/api/clips/{uuid4()}", headers=csrf_headers(foreign_client)
    )
    assert_equivalent_not_found(foreign_delete, missing_delete)
    with new_client() as guest_client:
        assert_problem(guest_client.delete(f"/api/clips/{clip}"), 401)

    hidden = owner_client.delete(
        f"/api/clips/{clip}", headers=csrf_headers(owner_client)
    )
    assert hidden.status_code == 200, hidden.text
    assert hidden.json() == {"id": str(clip), "outcome": "hidden"}
    clip_row = fetch_one(
        "SELECT is_public, is_hidden, is_deleting FROM clips WHERE id = :id",
        id=clip,
    )
    assert clip_row == {
        "is_public": False,
        "is_hidden": False,
        "is_deleting": False,
    }
    assert fetch_one(
        "SELECT count(*) AS count FROM dub_sessions WHERE clip_id = :id",
        id=clip,
    )["count"] == 2
    assert fetch_one(
        "SELECT count(*) AS count FROM dub_takes WHERE clip_id = :id",
        id=clip,
    )["count"] == 2
    assert fetch_one(
        "SELECT count(*) AS count FROM clip_segments WHERE clip_id = :id",
        id=clip,
    )["count"] == 1
    assert all(object_exists(storage, key) for key in keys)
    with new_client() as guest_client:
        assert guest_client.get(f"/api/clips/{clip}/details").status_code == 404
        assert str(clip) not in guest_client.get("/api/clips").text


def test_clip_deletion_rejects_processing_and_rendering(prefix, storage):
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "conflict-owner")
    with new_client() as foreign_client:
        foreign = register(foreign_client, prefix, "conflict-foreign")

    source_key = f"raw/clips/{uuid4()}/source.mp4"
    put_object(storage, source_key)
    processing_clip = insert_clip(
        owner["id"],
        status="processing",
        is_public=True,
        source_key=source_key,
    )
    response = owner_client.delete(
        f"/api/clips/{processing_clip}", headers=csrf_headers(owner_client)
    )
    assert_problem(response, 409)
    assert fetch_one(
        "SELECT status, is_public, is_deleting FROM clips WHERE id = :id",
        id=processing_clip,
    ) == {"status": "processing", "is_public": True, "is_deleting": False}
    assert object_exists(storage, source_key)

    render_result = f"renders/{uuid4()}/final.mp4"
    put_object(storage, render_result)
    rendering_clip = insert_clip(owner["id"], status="ready", is_public=True)
    rendering_session = insert_session(
        rendering_clip,
        foreign["id"],
        status="rendering",
        is_public=True,
        result_video_key=render_result,
    )
    response = owner_client.delete(
        f"/api/clips/{rendering_clip}", headers=csrf_headers(owner_client)
    )
    assert_problem(response, 409)
    assert fetch_one(
        "SELECT status, is_public, is_deleting FROM clips WHERE id = :id",
        id=rendering_clip,
    ) == {"status": "ready", "is_public": True, "is_deleting": False}
    assert fetch_one(
        "SELECT count(*) AS count FROM dub_sessions WHERE id = :id",
        id=rendering_session,
    )["count"] == 1
    assert object_exists(storage, render_result)


def test_clip_deletion_without_foreign_dubs_removes_objects_rows_and_keeps_quota(
    prefix, storage
):
    with new_client() as client:
        user = register(client, prefix, "physical-delete")
        created = client.post(
            "/api/clips/upload-url",
            json=_upload_payload(sha256="1" * 64),
            headers=csrf_headers(client),
        )
        assert created.status_code == 201, created.text
        clip = created.json()["clip"]["id"]
        source_key = fetch_one(
            "SELECT source_key FROM clips WHERE id = :id", id=clip
        )["source_key"]
        source_key = str(source_key)
        video_key = f"processed/clips/{clip}/video.mp4"
        background_key = f"processed/clips/{clip}/bg.wav"
        vocals_key = f"processed/clips/{clip}/vocals.wav"
        thumb_key = f"processed/clips/{clip}/thumb.jpg"
        execute(
            "UPDATE clips SET status = 'ready', is_public = true, duration_ms = 5000, "
            "video_key = :video_key, background_audio_key = :background_key, "
            "vocals_audio_key = :vocals_key, thumbnail_key = :thumb_key WHERE id = :id",
            id=clip,
            video_key=video_key,
            background_key=background_key,
            vocals_key=vocals_key,
            thumb_key=thumb_key,
        )
        keys = (source_key, video_key, background_key, vocals_key, thumb_key)
        for key in keys:
            put_object(storage, key)

        segment_one = insert_segment(clip, order_index=0)
        segment_two = insert_segment(clip, order_index=1)
        insert_translation(segment_one)
        insert_translation(segment_two)
        session_one = insert_session(
            clip, user["id"], status="ready", is_public=True
        )
        result_one = f"renders/{session_one}/final.mp4"
        take_one = f"takes/{session_one}/{segment_one}_{uuid4()}.webm"
        insert_take(session_one, clip, segment_one, take_one)
        session_two = insert_session(
            clip, user["id"], status="ready", is_public=True
        )
        result_two = f"renders/{session_two}/final.mp4"
        take_two = f"takes/{session_two}/{segment_two}_{uuid4()}.webm"
        insert_take(session_two, clip, segment_two, take_two)
        execute(
            "UPDATE dub_sessions SET result_video_key = :key WHERE id = :id",
            key=result_one,
            id=session_one,
        )
        execute(
            "UPDATE dub_sessions SET result_video_key = :key WHERE id = :id",
            key=result_two,
            id=session_two,
        )
        session_keys = (result_one, take_one, result_two, take_two)
        for key in session_keys:
            put_object(storage, key)
        unrelated_key = f"raw/clips/{uuid4()}/unrelated.mp4"
        put_object(storage, unrelated_key)

        deleted = client.delete(f"/api/clips/{clip}", headers=csrf_headers(client))
        assert deleted.status_code == 200, deleted.text
        assert deleted.json() == {"id": clip, "outcome": "deleted"}
        for table, column in (
            ("clips", "id"),
            ("clip_segments", "clip_id"),
            ("dub_sessions", "clip_id"),
            ("dub_takes", "clip_id"),
        ):
            assert fetch_one(
                f"SELECT count(*) AS count FROM {table} WHERE {column} = :id",
                id=clip,
            )["count"] == 0
        assert fetch_one(
            "SELECT count(*) AS count FROM clip_translations WHERE translated_text = 'translated' "
            "AND segment_id = :segment_id",
            segment_id=segment_one,
        )["count"] == 0
        reservation = fetch_one(
            "SELECT user_id, clip_id FROM clip_upload_reservations WHERE user_id = :user_id",
            user_id=user["id"],
        )
        assert str(reservation["user_id"]) == user["id"]
        assert reservation["clip_id"] is None
        for key in (*keys, *session_keys):
            assert not object_exists(storage, key)
        assert object_exists(storage, unrelated_key)

        for index in range(9):
            response = client.post(
                "/api/clips/upload-url",
                json=_upload_payload(sha256=f"{index + 2:064x}"),
                headers=csrf_headers(client),
            )
            assert response.status_code == 201, response.text
        assert_problem(
            client.post(
                "/api/clips/upload-url",
                json=_upload_payload(sha256="f" * 64),
                headers=csrf_headers(client),
            ),
            429,
        )


def test_clip_deletion_storage_failure_marks_deleting_and_retry_completes(
    prefix, storage, monkeypatch
):
    with new_client() as client:
        user = register(client, prefix, "clip-failure")
        source_key = f"raw/clips/{uuid4()}/source.mp4"
        video_key = f"processed/clips/{uuid4()}/video.mp4"
        thumb_key = f"processed/clips/{uuid4()}/thumb.jpg"
        clip = insert_clip(
            user["id"],
            status="ready",
            is_public=True,
            source_key=source_key,
            video_key=video_key,
            thumbnail_key=thumb_key,
        )
        segment = insert_segment(clip)
        result_key = f"renders/{uuid4()}/final.mp4"
        take_key = f"takes/{uuid4()}/{uuid4()}.webm"
        session = insert_session(
            clip, user["id"], status="ready", result_video_key=result_key
        )
        insert_take(session, clip, segment, take_key)
        for key in (source_key, video_key, result_key, take_key):
            put_object(storage, key)
        unrelated_key = f"raw/clips/{uuid4()}/unrelated.mp4"
        put_object(storage, unrelated_key)

        original_delete = app.state.storage.delete_object
        calls = 0

        def failing_delete(key):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("storage unavailable")
            return original_delete(key)

        monkeypatch.setattr(app.state.storage, "delete_object", failing_delete)
        failed = client.delete(f"/api/clips/{clip}", headers=csrf_headers(client))
        assert_problem(failed, 503)
        assert calls == 2
        assert fetch_one(
            "SELECT is_deleting FROM clips WHERE id = :id", id=clip
        )["is_deleting"] is True
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_sessions WHERE clip_id = :id",
            id=clip,
        )["count"] == 1
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_takes WHERE clip_id = :id",
            id=clip,
        )["count"] == 1
        remaining = [
            key
            for key in (source_key, video_key, thumb_key, result_key, take_key)
            if object_exists(storage, key)
        ]
        assert len(remaining) == 3
        with new_client() as visitor:
            assert visitor.get(f"/api/clips/{clip}/details").status_code == 404
            assert str(clip) not in visitor.get("/api/clips").text
        assert object_exists(storage, unrelated_key)

        monkeypatch.setattr(app.state.storage, "delete_object", original_delete)
        retried = client.delete(f"/api/clips/{clip}", headers=csrf_headers(client))
        assert retried.status_code == 200, retried.text
        assert retried.json() == {"id": str(clip), "outcome": "deleted"}
        assert fetch_one(
            "SELECT count(*) AS count FROM clips WHERE id = :id", id=clip
        )["count"] == 0
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_sessions WHERE clip_id = :id",
            id=clip,
        )["count"] == 0
        assert fetch_one(
            "SELECT count(*) AS count FROM dub_takes WHERE clip_id = :id",
            id=clip,
        )["count"] == 0
        for key in (source_key, video_key, thumb_key, result_key, take_key):
            assert not object_exists(storage, key)
        assert object_exists(storage, unrelated_key)
