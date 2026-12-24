from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from t12_helpers import (
    assert_equivalent_not_found,
    assert_problem,
    cleanup_prefix,
    csrf_headers,
    execute,
    fetch_all,
    fetch_one,
    insert_clip,
    insert_segment,
    insert_session,
    insert_take,
    new_client,
    object_exists,
    put_object,
    register,
    run_cli,
    set_admin,
    upgrade_database,
)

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


def _complaint_payload(target_type, target_id, **overrides):
    payload = {
        "target_type": target_type,
        "target_id": str(target_id),
        "category": "copyright",
        "comment": None,
    }
    payload.update(overrides)
    return payload


def test_admin_cli_grants_and_revokes_administrator(prefix):
    with new_client() as client:
        user = register(client, prefix, "cli-admin")
    assert fetch_one(
        "SELECT is_admin FROM users WHERE id = :id", id=user["id"]
    )["is_admin"] is False

    granted = run_cli("set-admin", user["email"], "--grant")
    assert granted.returncode == 0, granted.stderr
    assert fetch_one(
        "SELECT is_admin FROM users WHERE id = :id", id=user["id"]
    )["is_admin"] is True

    repeated = run_cli("set-admin", user["email"], "--grant")
    assert repeated.returncode == 0, repeated.stderr
    assert fetch_one(
        "SELECT is_admin FROM users WHERE id = :id", id=user["id"]
    )["is_admin"] is True

    revoked = run_cli("set-admin", user["email"], "--revoke")
    assert revoked.returncode == 0, revoked.stderr
    assert fetch_one(
        "SELECT is_admin FROM users WHERE id = :id", id=user["id"]
    )["is_admin"] is False

    missing = run_cli("set-admin", f"{prefix}-missing@example.test", "--grant")
    assert missing.returncode != 0


def test_admin_complaint_review_close_reopen_and_authorization(prefix):
    with new_client() as admin_client:
        admin = register(admin_client, prefix, "review-admin")
    with new_client() as regular_client:
        register(regular_client, prefix, "review-regular")
    with new_client() as reporter_client:
        reporter = register(reporter_client, prefix, "review-reporter")
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "review-owner")
    with new_client() as guest_client:
        pass
    set_admin(admin["id"])

    clip_one = insert_clip(owner["id"], title="Review clip one", is_public=True)
    clip_two = insert_clip(owner["id"], title="Review clip two", is_public=True)

    assert_problem(guest_client.get("/api/admin/complaints"), 401)
    forbidden_list = regular_client.get("/api/admin/complaints")
    assert_problem(forbidden_list, 403)
    assert "Review clip" not in forbidden_list.text
    assert_problem(regular_client.get(f"/api/admin/complaints/{uuid4()}"), 403)
    assert_problem(
        regular_client.post(
            f"/api/admin/complaints/{uuid4()}/close",
            json={"status": "resolved", "reason": "not allowed"},
            headers=csrf_headers(regular_client),
        ),
        403,
    )
    assert_problem(
        regular_client.put(
            f"/api/admin/moderation/clip/{clip_one}",
            json={"is_hidden": True, "reason": "not allowed"},
            headers={"X-CSRF-Token": "attacker-controlled"},
        ),
        403,
    )

    complaint_one = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", clip_one, category="spam"),
        headers=csrf_headers(reporter_client),
    )
    assert complaint_one.status_code == 201, complaint_one.text
    complaint_two = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload(
            "clip", clip_two, category="other", comment="Complaint two"
        ),
        headers=csrf_headers(reporter_client),
    )
    assert complaint_two.status_code == 201, complaint_two.text
    id_one = complaint_one.json()["id"]
    id_two = complaint_two.json()["id"]
    older = datetime.now(UTC) - timedelta(minutes=10)
    newer = datetime.now(UTC) - timedelta(minutes=5)
    execute(
        "UPDATE complaints SET created_at = :created_at WHERE id = :id",
        created_at=older,
        id=id_one,
    )
    execute(
        "UPDATE complaints SET created_at = :created_at WHERE id = :id",
        created_at=newer,
        id=id_two,
    )

    listed = admin_client.get("/api/admin/complaints")
    assert listed.status_code == 200, listed.text
    list_body = listed.json()
    assert set(list_body) == {"items", "total", "limit", "offset"}
    assert list_body["total"] == 2
    assert list_body["limit"] == 20
    assert list_body["offset"] == 0
    assert [item["id"] for item in list_body["items"]] == [id_two, id_one]
    expected_fields = {
        "id",
        "target_type",
        "target_id",
        "reporter_id",
        "category",
        "comment",
        "status",
        "created_at",
        "closed_at",
        "closed_by_admin_id",
    }
    for item in list_body["items"]:
        assert set(item) == expected_fields
        assert item["status"] == "open"
        assert item["closed_at"] is None
        assert item["closed_by_admin_id"] is None
        assert item["reporter_id"] == reporter["id"]
    for forbidden in (
        "password_hash",
        "email",
        "access_token",
        "csrf",
        "owner@example.test",
        "review-admin",
    ):
        assert forbidden not in listed.text

    paginated = admin_client.get(
        "/api/admin/complaints", params={"limit": 1, "offset": 1}
    )
    assert paginated.status_code == 200
    assert paginated.json()["total"] == 2
    assert [item["id"] for item in paginated.json()["items"]] == [id_one]
    for params in (
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"limit": "abc"},
    ):
        assert_problem(admin_client.get("/api/admin/complaints", params=params), 422)

    detail = admin_client.get(f"/api/admin/complaints/{id_two}")
    assert detail.status_code == 200, detail.text
    assert detail.json() == list_body["items"][0]
    assert_problem(admin_client.get(f"/api/admin/complaints/{uuid4()}"), 404)
    assert_problem(admin_client.get("/api/admin/complaints/not-a-uuid"), 422)

    for invalid in (
        {"status": "open", "reason": "cannot reopen"},
        {"status": "resolved"},
        {"status": "resolved", "reason": "   "},
        {"status": "resolved", "reason": "x" * 1001},
        {"status": "rejected", "reason": "no", "extra": True},
    ):
        assert_problem(
            admin_client.post(
                f"/api/admin/complaints/{id_two}/close",
                json=invalid,
                headers=csrf_headers(admin_client),
            ),
            422,
        )
    assert_problem(
        admin_client.post(
            f"/api/admin/complaints/{uuid4()}/close",
            json={"status": "resolved", "reason": "missing"},
            headers=csrf_headers(admin_client),
        ),
        404,
    )

    closed = admin_client.post(
        f"/api/admin/complaints/{id_two}/close",
        json={"status": "resolved", "reason": "Policy review complete"},
        headers=csrf_headers(admin_client),
    )
    assert closed.status_code == 200, closed.text
    closed_body = closed.json()
    assert closed_body["status"] == "resolved"
    assert closed_body["closed_at"] is not None
    assert closed_body["closed_by_admin_id"] == admin["id"]
    audit = fetch_all(
        "SELECT admin_id, action, target_type, target_id, reason, old_value, new_value, "
        "created_at FROM admin_audit_log WHERE target_id = :target_id",
        target_id=id_two,
    )
    assert len(audit) == 1
    assert str(audit[0]["admin_id"]) == admin["id"]
    assert audit[0]["action"] == "close_complaint"
    assert audit[0]["target_type"] == "complaint"
    assert audit[0]["reason"] == "Policy review complete"
    assert audit[0]["old_value"] == "open"
    assert audit[0]["new_value"] == "resolved"
    assert audit[0]["created_at"] is not None

    assert_problem(
        admin_client.post(
            f"/api/admin/complaints/{id_two}/close",
            json={"status": "rejected", "reason": "second close"},
            headers=csrf_headers(admin_client),
        ),
        409,
    )
    assert fetch_one(
        "SELECT count(*) AS count FROM admin_audit_log WHERE target_id = :target_id",
        target_id=id_two,
    )["count"] == 1

    rejected = admin_client.post(
        f"/api/admin/complaints/{id_one}/close",
        json={"status": "rejected", "reason": "No violation found"},
        headers=csrf_headers(admin_client),
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"

    reopened = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", clip_two, category="copyright"),
        headers=csrf_headers(reporter_client),
    )
    assert reopened.status_code == 201, reopened.text
    assert reopened.json()["id"] != id_two
    assert fetch_one(
        "SELECT count(*) AS count FROM complaints WHERE target_id = :target_id",
        target_id=clip_two,
    )["count"] == 2

    revoked = run_cli("set-admin", admin["email"], "--revoke")
    assert revoked.returncode == 0, revoked.stderr
    assert_problem(admin_client.get("/api/admin/complaints"), 403)


def test_admin_moderation_hide_unhide_reversible_audit_and_visibility(prefix, storage):
    with new_client() as admin_client:
        admin = register(admin_client, prefix, "moderate-admin")
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "moderate-owner")
    with new_client() as other_client:
        other = register(other_client, prefix, "moderate-other")
    with new_client() as guest_client:
        pass
    set_admin(admin["id"])

    source_key = f"raw/clips/{uuid4()}/source.mp4"
    video_key = f"processed/clips/{uuid4()}/video.mp4"
    thumb_key = f"processed/clips/{uuid4()}/thumb.jpg"
    dub_key = f"renders/{uuid4()}/final.mp4"
    for key in (source_key, video_key, thumb_key, dub_key):
        put_object(storage, key)
    clip = insert_clip(
        owner["id"],
        title="Moderated scene",
        status="ready",
        is_public=True,
        source_key=source_key,
        video_key=video_key,
        thumbnail_key=thumb_key,
    )
    segment = insert_segment(clip)
    dub = insert_session(
        clip, other["id"], status="ready", is_public=True, result_video_key=dub_key
    )
    other_take_key = f"takes/{uuid4()}/{uuid4()}.webm"
    put_object(storage, other_take_key)
    insert_take(dub, clip, segment, other_take_key)

    assert_problem(
        guest_client.put(
            f"/api/admin/moderation/clip/{clip}",
            json={"is_hidden": True, "reason": "guest"},
        ),
        401,
    )
    assert_problem(
        other_client.put(
            f"/api/admin/moderation/clip/{clip}",
            json={"is_hidden": True, "reason": "not admin"},
            headers=csrf_headers(other_client),
        ),
        403,
    )
    for invalid in (
        {"is_hidden": True},
        {"is_hidden": True, "reason": ""},
        {"is_hidden": True, "reason": "   "},
        {"is_hidden": True, "reason": "x" * 1001},
        {"is_hidden": "true", "reason": "strict"},
        {"is_hidden": True, "reason": "extra", "extra": True},
    ):
        assert_problem(
            admin_client.put(
                f"/api/admin/moderation/clip/{clip}",
                json=invalid,
                headers=csrf_headers(admin_client),
            ),
            422,
        )
    assert_problem(
        admin_client.put(
            f"/api/admin/moderation/clip/{uuid4()}",
            json={"is_hidden": True, "reason": "missing"},
            headers=csrf_headers(admin_client),
        ),
        404,
    )
    assert_problem(
        admin_client.put(
            f"/api/admin/moderation/user/{clip}",
            json={"is_hidden": True, "reason": "invalid target"},
            headers=csrf_headers(admin_client),
        ),
        422,
    )
    assert fetch_one(
        "SELECT is_hidden, is_public FROM clips WHERE id = :id", id=clip
    ) == {"is_hidden": False, "is_public": True}

    hidden_clip = admin_client.put(
        f"/api/admin/moderation/clip/{clip}",
        json={"is_hidden": True, "reason": "Copyright claim"},
        headers=csrf_headers(admin_client),
    )
    assert hidden_clip.status_code == 200, hidden_clip.text
    assert hidden_clip.json() == {
        "target_type": "clip",
        "target_id": str(clip),
        "is_hidden": True,
    }
    assert fetch_one(
        "SELECT is_hidden, is_public FROM clips WHERE id = :id", id=clip
    ) == {"is_hidden": True, "is_public": True}
    clip_audit = fetch_all(
        "SELECT admin_id, action, target_type, target_id, reason, old_value, new_value "
        "FROM admin_audit_log WHERE target_id = :target_id",
        target_id=clip,
    )
    assert len(clip_audit) == 1
    assert str(clip_audit[0]["admin_id"]) == admin["id"]
    assert clip_audit[0]["action"] == "hide"
    assert clip_audit[0]["target_type"] == "clip"
    assert clip_audit[0]["reason"] == "Copyright claim"
    assert clip_audit[0]["old_value"] is False
    assert clip_audit[0]["new_value"] is True

    repeated_hide = admin_client.put(
        f"/api/admin/moderation/clip/{clip}",
        json={"is_hidden": True, "reason": "Repeated hide"},
        headers=csrf_headers(admin_client),
    )
    assert repeated_hide.status_code == 200
    assert fetch_one(
        "SELECT count(*) AS count FROM admin_audit_log WHERE target_id = :target_id",
        target_id=clip,
    )["count"] == 1

    assert str(clip) not in guest_client.get("/api/clips").text
    assert_equivalent_not_found(
        guest_client.get(f"/api/clips/{clip}/details"),
        guest_client.get(f"/api/clips/{uuid4()}/details"),
    )
    assert_equivalent_not_found(
        other_client.get(f"/api/clips/{clip}/details"),
        other_client.get(f"/api/clips/{uuid4()}/details"),
    )
    owner_detail = owner_client.get(f"/api/clips/{clip}/details")
    assert owner_detail.status_code == 200
    assert owner_detail.json()["is_hidden"] is True
    assert owner_detail.json()["video_url"] is not None

    republished = owner_client.put(
        f"/api/clips/{clip}/publication",
        json={"is_public": False},
        headers=csrf_headers(owner_client),
    )
    assert republished.status_code == 200
    republished = owner_client.put(
        f"/api/clips/{clip}/publication",
        json={"is_public": True},
        headers=csrf_headers(owner_client),
    )
    assert republished.status_code == 200
    assert fetch_one(
        "SELECT is_hidden, is_public FROM clips WHERE id = :id", id=clip
    ) == {"is_hidden": True, "is_public": True}
    assert guest_client.get(f"/api/clips/{clip}/details").status_code == 404

    hidden_clip_complaint = other_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", clip),
        headers=csrf_headers(other_client),
    )
    assert_equivalent_not_found(
        hidden_clip_complaint,
        other_client.post(
            "/api/complaints",
            json=_complaint_payload("clip", uuid4()),
            headers=csrf_headers(other_client),
        ),
    )

    hidden_dub = admin_client.put(
        f"/api/admin/moderation/dub_session/{dub}",
        json={"is_hidden": True, "reason": "Abusive dub"},
        headers=csrf_headers(admin_client),
    )
    assert hidden_dub.status_code == 200, hidden_dub.text
    assert hidden_dub.json() == {
        "target_type": "dub_session",
        "target_id": str(dub),
        "is_hidden": True,
    }
    assert fetch_one(
        "SELECT is_hidden, is_public FROM dub_sessions WHERE id = :id", id=dub
    ) == {"is_hidden": True, "is_public": True}
    assert guest_client.get(f"/api/clips/{clip}/details").status_code == 404
    dub_audit = fetch_all(
        "SELECT action, target_type, old_value, new_value FROM admin_audit_log "
        "WHERE target_id = :target_id",
        target_id=dub,
    )
    assert dub_audit == [
        {
            "action": "hide",
            "target_type": "dub_session",
            "old_value": False,
            "new_value": True,
        }
    ]

    unhidden_clip = admin_client.put(
        f"/api/admin/moderation/clip/{clip}",
        json={"is_hidden": False, "reason": "Restored after review"},
        headers=csrf_headers(admin_client),
    )
    assert unhidden_clip.status_code == 200
    assert unhidden_clip.json()["is_hidden"] is False
    assert guest_client.get(f"/api/clips/{clip}/details").status_code == 200
    assert str(clip) in guest_client.get("/api/clips").text
    assert guest_client.get(f"/api/clips/{clip}/details").json()["public_dubs"] == []
    assert_equivalent_not_found(
        other_client.post(
            "/api/complaints",
            json=_complaint_payload("dub_session", dub),
            headers=csrf_headers(other_client),
        ),
        other_client.post(
            "/api/complaints",
            json=_complaint_payload("dub_session", uuid4()),
            headers=csrf_headers(other_client),
        ),
    )

    unhidden_dub = admin_client.put(
        f"/api/admin/moderation/dub_session/{dub}",
        json={"is_hidden": False, "reason": "Dub restored"},
        headers=csrf_headers(admin_client),
    )
    assert unhidden_dub.status_code == 200
    assert unhidden_dub.json()["is_hidden"] is False
    visible_dubs = guest_client.get(f"/api/clips/{clip}/details").json()["public_dubs"]
    assert [item["id"] for item in visible_dubs] == [str(dub)]
    assert visible_dubs[0]["result_video_url"] is not None

    clip_audits = fetch_all(
        "SELECT action, old_value, new_value FROM admin_audit_log "
        "WHERE target_id = :target_id ORDER BY created_at, action",
        target_id=clip,
    )
    assert {row["action"] for row in clip_audits} == {"hide", "unhide"}
    unhide_audit = next(row for row in clip_audits if row["action"] == "unhide")
    assert unhide_audit["old_value"] is True
    assert unhide_audit["new_value"] is False
    dub_audits = fetch_all(
        "SELECT action, old_value, new_value FROM admin_audit_log "
        "WHERE target_id = :target_id ORDER BY created_at, action",
        target_id=dub,
    )
    assert {row["action"] for row in dub_audits} == {"hide", "unhide"}
    all_objects = (source_key, video_key, thumb_key, dub_key, other_take_key)
    assert all(object_exists(storage, key) for key in all_objects)

    assert_problem(
        other_client.put(
            f"/api/admin/moderation/clip/{clip}",
            json={"is_hidden": True, "reason": "not admin"},
            headers=csrf_headers(other_client),
        ),
        403,
    )
    assert fetch_one(
        "SELECT is_hidden FROM clips WHERE id = :id", id=clip
    )["is_hidden"] is False
