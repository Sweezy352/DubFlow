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
    insert_session,
    new_client,
    register,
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


def _complaint_payload(target_type, target_id, **overrides):
    payload = {
        "target_type": target_type,
        "target_id": str(target_id),
        "category": "copyright",
        "comment": None,
    }
    payload.update(overrides)
    return payload


def test_complaint_submission_policy_validation_duplicates_and_privacy(prefix):
    with new_client() as reporter_client:
        reporter = register(reporter_client, prefix, "complaint-reporter")
    with new_client() as other_reporter_client:
        register(other_reporter_client, prefix, "complaint-other")
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "complaint-owner")
    with new_client() as guest_client:
        pass

    public_clip = insert_clip(owner["id"], status="ready", is_public=True)
    public_dub = insert_session(public_clip, owner["id"], status="ready", is_public=True)
    private_clip = insert_clip(owner["id"], status="ready", is_public=False)
    hidden_clip = insert_clip(
        owner["id"], status="ready", is_public=True, is_hidden=True
    )
    deleting_clip = insert_clip(
        owner["id"], status="ready", is_public=True, is_deleting=True
    )
    processing_clip = insert_clip(owner["id"], status="processing", is_public=True)
    private_dub = insert_session(
        public_clip, owner["id"], status="ready", is_public=False
    )
    draft_dub = insert_session(public_clip, owner["id"], status="draft", is_public=True)
    hidden_dub = insert_session(
        public_clip, owner["id"], status="ready", is_public=True, is_hidden=True
    )
    deleting_dub = insert_session(
        public_clip, owner["id"], status="ready", is_public=True, is_deleting=True
    )
    private_parent = insert_clip(owner["id"], status="ready", is_public=False)
    dub_on_private_parent = insert_session(
        private_parent, owner["id"], status="ready", is_public=True
    )

    valid_payload = _complaint_payload("clip", public_clip)
    assert_problem(
        guest_client.post("/api/complaints", json=valid_payload),
        401,
    )
    assert_problem(
        reporter_client.post("/api/complaints", json=valid_payload),
        403,
    )
    assert_problem(
        reporter_client.post(
            "/api/complaints",
            json=valid_payload,
            headers={"X-CSRF-Token": "attacker-controlled"},
        ),
        403,
    )

    invalid_payloads = [
        {**valid_payload, "category": "legal"},
        {**valid_payload, "target_type": "user"},
        {**valid_payload, "unexpected": True},
        {**valid_payload, "target_id": "not-a-uuid"},
        {**valid_payload, "category": "other", "comment": None},
        {**valid_payload, "category": "other", "comment": "   "},
        {**valid_payload, "category": "other", "comment": "x" * 1001},
    ]
    for payload in invalid_payloads:
        assert_problem(
            reporter_client.post(
                "/api/complaints",
                json=payload,
                headers=csrf_headers(reporter_client),
            ),
            422,
        )
    assert fetch_one(
        "SELECT count(*) AS count FROM complaints WHERE reporter_id = :id",
        id=reporter["id"],
    )["count"] == 0

    with new_client() as missing_probe:
        missing_response = missing_probe.post(
            "/api/complaints",
            json=_complaint_payload("clip", uuid4()),
        )
    assert missing_response.status_code == 401
    missing_for_reporter = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", uuid4()),
        headers=csrf_headers(reporter_client),
    )
    assert missing_for_reporter.status_code == 404
    assert_problem(missing_for_reporter, 404)

    for target_type, target_id in (
        ("clip", private_clip),
        ("clip", hidden_clip),
        ("clip", deleting_clip),
        ("clip", processing_clip),
        ("dub_session", private_dub),
        ("dub_session", draft_dub),
        ("dub_session", hidden_dub),
        ("dub_session", deleting_dub),
        ("dub_session", dub_on_private_parent),
    ):
        response = reporter_client.post(
            "/api/complaints",
            json=_complaint_payload(target_type, target_id),
            headers=csrf_headers(reporter_client),
        )
        assert_equivalent_not_found(response, missing_for_reporter)

    assert_problem(
        owner_client.post(
            "/api/complaints",
            json=_complaint_payload("clip", public_clip),
            headers=csrf_headers(owner_client),
        ),
        403,
    )
    assert_problem(
        owner_client.post(
            "/api/complaints",
            json=_complaint_payload("dub_session", public_dub),
            headers=csrf_headers(owner_client),
        ),
        403,
    )

    long_comment = "x" * 1000
    created = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload(
            "clip", public_clip, category="other", comment=long_comment
        ),
        headers=csrf_headers(reporter_client),
    )
    assert created.status_code == 201, created.text
    created_body = created.json()
    assert set(created_body) == {
        "id",
        "target_type",
        "target_id",
        "category",
        "comment",
        "created_at",
    }
    assert created_body["target_type"] == "clip"
    assert created_body["target_id"] == str(public_clip)
    assert created_body["category"] == "other"
    assert created_body["comment"] == long_comment
    assert "status" not in created_body
    assert "reporter_id" not in created_body
    stored = fetch_one(
        "SELECT reporter_id, status, category, comment FROM complaints WHERE id = :id",
        id=created_body["id"],
    )
    assert str(stored["reporter_id"]) == reporter["id"]
    assert stored["status"] == "open"
    assert stored["category"] == "other"
    assert stored["comment"] == long_comment

    duplicate = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload(
            "clip", public_clip, category="copyright", comment="different"
        ),
        headers=csrf_headers(reporter_client),
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json() == created_body
    assert fetch_one(
        "SELECT count(*) AS count FROM complaints WHERE reporter_id = :id",
        id=reporter["id"],
    )["count"] == 1

    dub_created = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("dub_session", public_dub),
        headers=csrf_headers(reporter_client),
    )
    assert dub_created.status_code == 201, dub_created.text
    assert dub_created.json()["target_type"] == "dub_session"
    assert dub_created.json()["target_id"] == str(public_dub)
    assert dub_created.json()["comment"] is None

    other_created = other_reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", public_clip),
        headers=csrf_headers(other_reporter_client),
    )
    assert other_created.status_code == 201, other_created.text
    assert other_created.json()["id"] != created_body["id"]
    assert fetch_one(
        "SELECT count(*) AS count FROM complaints WHERE target_id = :id",
        id=public_clip,
    )["count"] == 2


def test_complaint_rate_limit_ten_new_per_hour_and_duplicate_not_counted(prefix):
    with new_client() as reporter_client:
        reporter = register(reporter_client, prefix, "rate-reporter")
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "rate-owner")

    targets = [
        insert_clip(owner["id"], title=f"Target {index}", status="ready", is_public=True)
        for index in range(11)
    ]
    complaint_ids = []
    for index in range(10):
        response = reporter_client.post(
            "/api/complaints",
            json=_complaint_payload("clip", targets[index]),
            headers=csrf_headers(reporter_client),
        )
        assert response.status_code == 201, response.text
        complaint_ids.append(response.json()["id"])

    duplicate = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", targets[0]),
        headers=csrf_headers(reporter_client),
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == complaint_ids[0]
    assert fetch_one(
        "SELECT count(*) AS count FROM complaints WHERE reporter_id = :id",
        id=reporter["id"],
    )["count"] == 10

    limited = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", targets[10]),
        headers=csrf_headers(reporter_client),
    )
    assert_problem(limited, 429)
    assert limited.headers["retry-after"].isdigit()
    assert len(
        fetch_all(
            "SELECT id FROM complaints WHERE reporter_id = :id", id=reporter["id"]
        )
    ) == 10

    old_time = datetime.now(UTC) - timedelta(hours=2)
    execute(
        "UPDATE complaints SET created_at = :old_time WHERE reporter_id = :id",
        old_time=old_time,
        id=reporter["id"],
    )
    after_window = reporter_client.post(
        "/api/complaints",
        json=_complaint_payload("clip", targets[10]),
        headers=csrf_headers(reporter_client),
    )
    assert after_window.status_code == 201, after_window.text
    assert fetch_one(
        "SELECT count(*) AS count FROM complaints WHERE reporter_id = :id",
        id=reporter["id"],
    )["count"] == 11
