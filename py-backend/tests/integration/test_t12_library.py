from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from t12_helpers import (
    assert_equivalent_not_found,
    assert_presigned_get,
    assert_problem,
    cleanup_prefix,
    csrf_headers,
    fetch_object_via_url,
    fetch_one,
    insert_clip,
    insert_session,
    new_client,
    put_object,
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


@pytest.fixture(scope="session")
def storage():
    from app.services.s3 import S3Storage

    return S3Storage.from_environment()


def test_public_library_filters_paginates_and_hides_non_public(prefix):
    with new_client() as client:
        owner = register(client, prefix, "library-owner")
    base = datetime(2026, 1, 1, tzinfo=UTC)
    anime_new = insert_clip(
        owner["id"],
        title="Anime newest",
        source_type="anime",
        status="ready",
        is_public=True,
        created_at=base + timedelta(minutes=50),
    )
    movie_mid = insert_clip(
        owner["id"],
        title="Movie middle",
        source_type="movie",
        original_lang="en",
        target_lang="ru",
        status="ready",
        is_public=True,
        created_at=base + timedelta(minutes=40),
    )
    anime_old = insert_clip(
        owner["id"],
        title="Anime old",
        source_type="anime",
        status="ready",
        is_public=True,
        created_at=base + timedelta(minutes=30),
    )
    game_oldest = insert_clip(
        owner["id"],
        title="Game oldest",
        source_type="game",
        status="ready",
        is_public=True,
        created_at=base + timedelta(minutes=20),
    )

    insert_clip(
        owner["id"],
        title="Private ready",
        status="ready",
        is_public=False,
        error_message="internal-private-error",
        created_at=base + timedelta(minutes=90),
    )
    insert_clip(
        owner["id"],
        title="Uploading public",
        status="uploading",
        is_public=True,
        created_at=base + timedelta(minutes=80),
    )
    insert_clip(
        owner["id"],
        title="Processing public",
        status="processing",
        is_public=True,
        created_at=base + timedelta(minutes=70),
    )
    insert_clip(
        owner["id"],
        title="Failed public",
        status="failed",
        is_public=True,
        error_message="internal-failure",
        created_at=base + timedelta(minutes=60),
    )
    insert_clip(
        owner["id"],
        title="Moderated hidden",
        status="ready",
        is_public=True,
        is_hidden=True,
        created_at=base + timedelta(minutes=100),
    )
    insert_clip(
        owner["id"],
        title="Deleting clip",
        status="ready",
        is_public=True,
        is_deleting=True,
        created_at=base + timedelta(minutes=110),
    )

    with new_client() as guest:
        response = guest.get("/api/clips")
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body) == {"items", "total", "limit", "offset"}
        assert body["total"] == 4
        assert body["limit"] == 20
        assert body["offset"] == 0
        assert [item["id"] for item in body["items"]] == [
            str(anime_new),
            str(movie_mid),
            str(anime_old),
            str(game_oldest),
        ]
        expected_item_fields = {
            "id",
            "title",
            "source_type",
            "original_lang",
            "target_lang",
            "duration_ms",
            "created_at",
        }
        for item in body["items"]:
            assert set(item) == expected_item_fields
        for forbidden in (
            "Private ready",
            "Uploading public",
            "Processing public",
            "Failed public",
            "Moderated hidden",
            "Deleting clip",
            "internal-private-error",
            "internal-failure",
            "source_key",
            "video_key",
            "thumbnail_key",
            "http://",
        ):
            assert forbidden not in response.text

        filtered = guest.get("/api/clips", params={"source_type": "anime"})
        assert filtered.status_code == 200
        assert filtered.json()["total"] == 2
        assert [item["id"] for item in filtered.json()["items"]] == [
            str(anime_new),
            str(anime_old),
        ]
        assert guest.get(
            "/api/clips", params={"source_type": "movie"}
        ).json()["total"] == 1
        assert guest.get("/api/clips", params={"source_type": "game"}).json()["total"] == 1

        paginated = guest.get("/api/clips", params={"limit": 2, "offset": 1})
        assert paginated.status_code == 200, paginated.text
        assert paginated.json()["total"] == 4
        assert paginated.json()["limit"] == 2
        assert paginated.json()["offset"] == 1
        assert [item["id"] for item in paginated.json()["items"]] == [
            str(movie_mid),
            str(anime_old),
        ]

        for params in (
            {"source_type": "book"},
            {"limit": 0},
            {"limit": 101},
            {"offset": -1},
            {"limit": "abc"},
        ):
            assert_problem(guest.get("/api/clips", params=params), 422)


def test_public_library_uses_stable_id_tie_break(prefix):
    with new_client() as client:
        owner = register(client, prefix, "tie-owner")
    created_at = datetime(2026, 2, 1, tzinfo=UTC)
    low_id = UUID("10000000-0000-4000-8000-000000000001")
    high_id = UUID("10000000-0000-4000-8000-000000000002")
    secret_id = UUID("10000000-0000-4000-8000-000000000003")
    insert_clip(owner["id"], clip_id=low_id, title="Low", is_public=True, created_at=created_at)
    insert_clip(
        owner["id"],
        clip_id=high_id,
        title="High",
        is_public=True,
        created_at=created_at,
    )
    insert_clip(
        owner["id"],
        clip_id=secret_id,
        title="Private tie",
        is_public=False,
        created_at=created_at,
    )

    with new_client() as guest:
        response = guest.get("/api/clips")
        assert response.status_code == 200, response.text
        assert [item["id"] for item in response.json()["items"]] == [
            str(high_id),
            str(low_id),
        ]
        assert response.json()["total"] == 2


def test_scene_detail_visibility_public_dubs_and_presigned_get_urls(prefix, storage):
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "detail-owner")
    with new_client() as other_client:
        other = register(other_client, prefix, "detail-other")
    with new_client() as guest_client:
        pass

    private_video_key = f"processed/clips/{uuid4()}/video.mp4"
    private_thumb_key = f"processed/clips/{uuid4()}/thumb.jpg"
    put_object(storage, private_video_key, b"private-video", "video/mp4")
    put_object(storage, private_thumb_key, b"private-thumb", "image/jpeg")
    private_clip = insert_clip(
        owner["id"],
        status="processing",
        is_public=False,
        title="Owner processing scene",
        video_key=private_video_key,
        thumbnail_key=private_thumb_key,
        error_message="owner-only processing diagnostic",
    )

    response = owner_client.get(f"/api/clips/{private_clip}/details")
    assert response.status_code == 200, response.text
    owner_body = response.json()
    assert owner_body["id"] == str(private_clip)
    assert owner_body["status"] == "processing"
    assert owner_body["error_message"] == "owner-only processing diagnostic"
    assert owner_body["is_public"] is False
    assert owner_body["is_hidden"] is False
    assert owner_body["public_dubs"] == []
    assert_presigned_get(owner_body["video_url"])
    assert_presigned_get(owner_body["thumbnail_url"])
    assert fetch_object_via_url(owner_body["video_url"]).content == b"private-video"
    assert fetch_object_via_url(owner_body["thumbnail_url"]).content == b"private-thumb"
    for forbidden in ("source_key", "video_key", "thumbnail_key", "object_key"):
        assert forbidden not in response.text

    missing_response = other_client.get(f"/api/clips/{uuid4()}/details")
    other_private = other_client.get(f"/api/clips/{private_clip}/details")
    assert_equivalent_not_found(other_private, missing_response)
    guest_private = guest_client.get(f"/api/clips/{private_clip}/details")
    assert_equivalent_not_found(guest_private, missing_response)

    public_video_key = f"processed/clips/{uuid4()}/video.mp4"
    public_thumb_key = f"processed/clips/{uuid4()}/thumb.jpg"
    put_object(storage, public_video_key, b"public-video", "video/mp4")
    put_object(storage, public_thumb_key, b"public-thumb", "image/jpeg")
    public_clip = insert_clip(
        owner["id"],
        status="ready",
        is_public=True,
        title="Public ready scene",
        source_type="movie",
        original_lang="en",
        target_lang="ru",
        error_message="internal-public-scene diagnostic",
        video_key=public_video_key,
        thumbnail_key=public_thumb_key,
    )

    base = datetime(2026, 3, 1, tzinfo=UTC)
    new_dub_key = f"renders/{uuid4()}/final.mp4"
    old_dub_key = f"renders/{uuid4()}/final.mp4"
    put_object(storage, new_dub_key, b"new-dub", "video/mp4")
    put_object(storage, old_dub_key, b"old-dub", "video/mp4")
    new_public_dub = insert_session(
        public_clip,
        other["id"],
        result_video_key=new_dub_key,
        status="ready",
        is_public=True,
        created_at=base + timedelta(minutes=2),
    )
    old_public_dub = insert_session(
        public_clip,
        owner["id"],
        result_video_key=old_dub_key,
        status="ready",
        is_public=True,
        target_lang="ru",
        selected_role="speaker-1",
        sync_mode="free",
        created_at=base + timedelta(minutes=1),
    )
    insert_session(
        public_clip,
        other["id"],
        result_video_key=f"renders/{uuid4()}/private.mp4",
        status="ready",
        is_public=False,
        created_at=base + timedelta(minutes=10),
    )
    insert_session(
        public_clip,
        other["id"],
        result_video_key=f"renders/{uuid4()}/draft.mp4",
        status="draft",
        is_public=True,
        created_at=base + timedelta(minutes=11),
    )
    insert_session(
        public_clip,
        other["id"],
        result_video_key=f"renders/{uuid4()}/hidden.mp4",
        status="ready",
        is_public=True,
        is_hidden=True,
        created_at=base + timedelta(minutes=12),
    )
    insert_session(
        public_clip,
        other["id"],
        result_video_key=f"renders/{uuid4()}/deleting.mp4",
        status="ready",
        is_public=True,
        is_deleting=True,
        created_at=base + timedelta(minutes=13),
    )

    response = guest_client.get(f"/api/clips/{public_clip}/details")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "id",
        "title",
        "status",
        "duration_ms",
        "error_message",
        "source_type",
        "original_lang",
        "target_lang",
        "is_public",
        "is_hidden",
        "created_at",
        "video_url",
        "thumbnail_url",
        "public_dubs",
    }
    assert body["source_type"] == "movie"
    assert body["original_lang"] == "en"
    assert body["target_lang"] == "ru"
    assert body["is_public"] is True
    assert body["is_hidden"] is False
    assert body["error_message"] is None
    assert "internal-public-scene diagnostic" not in response.text
    assert_presigned_get(body["video_url"])
    assert_presigned_get(body["thumbnail_url"])
    assert fetch_object_via_url(body["video_url"]).content == b"public-video"
    assert fetch_object_via_url(body["thumbnail_url"]).content == b"public-thumb"

    assert [dub["id"] for dub in body["public_dubs"]] == [
        str(new_public_dub),
        str(old_public_dub),
    ]
    for dub in body["public_dubs"]:
        assert set(dub) == {
            "id",
            "target_lang",
            "selected_role",
            "sync_mode",
            "created_at",
            "result_video_url",
        }
        assert_presigned_get(dub["result_video_url"])
    assert fetch_object_via_url(body["public_dubs"][0]["result_video_url"]).content == (
        b"new-dub"
    )
    assert fetch_object_via_url(body["public_dubs"][1]["result_video_url"]).content == (
        b"old-dub"
    )
    for forbidden in (
        "source_key",
        "video_key",
        "thumbnail_key",
        "result_video_key",
        "object_key",
        "owner@example.test",
        "other@example.test",
        "username",
        "email",
    ):
        assert forbidden not in response.text

    processing_public = insert_clip(
        owner["id"],
        status="processing",
        is_public=True,
        title="Public processing hidden from others",
    )
    other_processing = other_client.get(f"/api/clips/{processing_public}/details")
    assert_equivalent_not_found(
        other_processing, other_client.get(f"/api/clips/{uuid4()}/details")
    )
    assert_equivalent_not_found(
        guest_client.get(f"/api/clips/{processing_public}/details"),
        guest_client.get(f"/api/clips/{uuid4()}/details"),
    )

    hidden_clip = insert_clip(
        owner["id"],
        status="ready",
        is_public=True,
        is_hidden=True,
        title="Admin hidden scene",
        video_key=public_video_key,
    )
    hidden_for_owner = owner_client.get(f"/api/clips/{hidden_clip}/details")
    assert hidden_for_owner.status_code == 200, hidden_for_owner.text
    assert hidden_for_owner.json()["is_hidden"] is True
    assert_presigned_get(hidden_for_owner.json()["video_url"])
    assert_equivalent_not_found(
        other_client.get(f"/api/clips/{hidden_clip}/details"),
        other_client.get(f"/api/clips/{uuid4()}/details"),
    )
    assert_equivalent_not_found(
        guest_client.get(f"/api/clips/{hidden_clip}/details"),
        guest_client.get(f"/api/clips/{uuid4()}/details"),
    )

    deleting_clip = insert_clip(
        owner["id"],
        status="ready",
        is_public=True,
        is_deleting=True,
        title="Deleting scene",
        video_key=public_video_key,
    )
    for client in (owner_client, other_client, guest_client):
        assert_equivalent_not_found(
            client.get(f"/api/clips/{deleting_clip}/details"),
            client.get(f"/api/clips/{uuid4()}/details"),
        )

    null_media_clip = insert_clip(
        owner["id"],
        status="ready",
        is_public=True,
        title="No processed media yet",
    )
    null_media = guest_client.get(f"/api/clips/{null_media_clip}/details")
    assert null_media.status_code == 200
    assert null_media.json()["video_url"] is None
    assert null_media.json()["thumbnail_url"] is None


def test_publication_requires_owner_csrf_and_works_in_any_status(prefix):
    with new_client() as owner_client:
        owner = register(owner_client, prefix, "publish-owner")
    with new_client() as other_client:
        register(other_client, prefix, "publish-other")
    private_ready = insert_clip(owner["id"], status="ready", is_public=False)
    private_dub = insert_session(
        private_ready,
        owner["id"],
        status="ready",
        is_public=False,
        result_video_key=f"renders/{uuid4()}/private.mp4",
    )
    uploading_clip = insert_clip(owner["id"], status="uploading", is_public=False)
    hidden_clip = insert_clip(
        owner["id"], status="ready", is_public=False, is_hidden=True
    )

    with new_client() as guest_client:
        assert_problem(
            guest_client.put(
                f"/api/clips/{private_ready}/publication",
                json={"is_public": True},
            ),
            401,
        )
        assert_problem(owner_client.put(
            f"/api/clips/{private_ready}/publication",
            json={"is_public": True},
        ), 403)
        assert_problem(
            owner_client.put(
                f"/api/clips/{private_ready}/publication",
                json={"is_public": True},
                headers={"X-CSRF-Token": "attacker-controlled"},
            ),
            403,
        )
        for invalid in (
            {},
            {"is_public": "true"},
            {"is_public": True, "unexpected": True},
        ):
            assert_problem(
                owner_client.put(
                    f"/api/clips/{private_ready}/publication",
                    json=invalid,
                    headers=csrf_headers(owner_client),
                ),
                422,
            )

        foreign = other_client.put(
            f"/api/clips/{private_ready}/publication",
            json={"is_public": True},
            headers=csrf_headers(other_client),
        )
        missing = other_client.put(
            f"/api/clips/{uuid4()}/publication",
            json={"is_public": True},
            headers=csrf_headers(other_client),
        )
        assert_equivalent_not_found(foreign, missing)

        published = owner_client.put(
            f"/api/clips/{private_ready}/publication",
            json={"is_public": True},
            headers=csrf_headers(owner_client),
        )
        assert published.status_code == 200, published.text
        assert published.json() == {"id": str(private_ready), "is_public": True}
        assert guest_client.get(f"/api/clips/{private_ready}/details").status_code == 200
        library = guest_client.get("/api/clips").json()
        assert str(private_ready) in [item["id"] for item in library["items"]]
        assert str(private_dub) not in guest_client.get(
            f"/api/clips/{private_ready}/details"
        ).text

        unpublished = owner_client.put(
            f"/api/clips/{private_ready}/publication",
            json={"is_public": False},
            headers=csrf_headers(owner_client),
        )
        assert unpublished.status_code == 200
        assert unpublished.json()["is_public"] is False
        assert guest_client.get(f"/api/clips/{private_ready}/details").status_code == 404
        assert str(private_ready) not in guest_client.get("/api/clips").text

        uploading_publish = owner_client.put(
            f"/api/clips/{uploading_clip}/publication",
            json={"is_public": True},
            headers=csrf_headers(owner_client),
        )
        assert uploading_publish.status_code == 200
        assert uploading_publish.json()["is_public"] is True
        assert guest_client.get(f"/api/clips/{uploading_clip}/details").status_code == 404
        assert str(uploading_clip) not in guest_client.get("/api/clips").text
        assert fetch_one(
            "SELECT is_public FROM clips WHERE id = :id", id=uploading_clip
        )["is_public"] is True
        from t12_helpers import execute

        execute(
            "UPDATE clips SET status = 'ready' WHERE id = :id",
            id=uploading_clip,
        )
        assert guest_client.get(f"/api/clips/{uploading_clip}/details").status_code == 200
        assert str(uploading_clip) in guest_client.get("/api/clips").text

        hidden_publish = owner_client.put(
            f"/api/clips/{hidden_clip}/publication",
            json={"is_public": True},
            headers=csrf_headers(owner_client),
        )
        assert hidden_publish.status_code == 200
        assert hidden_publish.json()["is_public"] is True
        assert fetch_one(
            "SELECT is_hidden FROM clips WHERE id = :id", id=hidden_clip
        )["is_hidden"] is True
        assert guest_client.get(f"/api/clips/{hidden_clip}/details").status_code == 404
        assert str(hidden_clip) not in guest_client.get("/api/clips").text
