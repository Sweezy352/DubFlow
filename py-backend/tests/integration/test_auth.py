import os
import secrets
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.main import app

pytestmark = pytest.mark.integration

BACKEND_ROOT = Path(__file__).parents[2]
ALEMBIC_CONFIG = BACKEND_ROOT / "alembic.ini"


@pytest.fixture(scope="module")
def auth_test_prefix():
    engine = create_engine(os.environ["DATABASE_URL"])
    config = Config(str(ALEMBIC_CONFIG))
    command.upgrade(config, "head")
    prefix = f"t03-{uuid.uuid4().hex}"
    yield prefix
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM clips WHERE source_key LIKE :prefix"),
            {"prefix": f"raw/clips/{prefix}/%"},
        )
        connection.execute(
            text("DELETE FROM users WHERE email LIKE :prefix"),
            {"prefix": f"{prefix}-%@example.test"},
        )
    engine.dispose()


@pytest.fixture
def client():
    with _new_test_client() as test_client:
        yield test_client


def _new_test_client():
    address = "127." + ".".join(str(secrets.randbelow(256)) for _ in range(3))
    return TestClient(app, client=(address, 12345))


def _credentials(prefix, name="user"):
    return {
        "username": f"{name}-{prefix}",
        "email": f"{prefix}-{name}@example.test",
        "password": "a-test-password",
    }


def _assert_problem(response, status):
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == status
    assert body["title"]
    assert "detail" in body


def test_registration_hashes_password_sets_auth_and_csrf_cookies_and_me(client, auth_test_prefix):
    credentials = _credentials(auth_test_prefix)
    response = client.post("/api/auth/register", json=credentials)

    assert response.status_code == 201
    assert response.json() == {
        "id": response.json()["id"],
        "username": credentials["username"],
        "email": credentials["email"],
    }
    cookies = response.headers.get_list("set-cookie")
    auth_cookie = next(cookie for cookie in cookies if cookie.startswith("access_token="))
    csrf_cookie = next(cookie for cookie in cookies if cookie.startswith("csrf_token="))
    assert "httponly" in auth_cookie.lower()
    assert "samesite=lax" in auth_cookie.lower()
    assert "max-age=86400" in auth_cookie.lower()
    assert "httponly" not in csrf_cookie.lower()
    assert "samesite=lax" in csrf_cookie.lower()
    assert "access_token" not in response.text
    assert "password_hash" not in response.text

    with create_engine(os.environ["DATABASE_URL"]).connect() as connection:
        password_hash = connection.execute(
            text("SELECT password_hash FROM users WHERE email = :email"),
            {"email": credentials["email"]},
        ).scalar_one()
    assert password_hash != credentials["password"]
    assert password_hash.startswith("$argon2")

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == response.json()

    csrf_token = client.cookies.get("csrf_token")
    blocked = client.post("/api/auth/register", json=_credentials(auth_test_prefix, "blocked"))
    _assert_problem(blocked, 403)
    forged = client.post(
        "/api/auth/register",
        json=_credentials(auth_test_prefix, "forged"),
        headers={"X-CSRF-Token": "attacker-controlled", "Origin": "http://localhost:3000"},
    )
    _assert_problem(forged, 403)
    assert forged.headers["access-control-allow-origin"] == "http://localhost:3000"
    allowed = client.post(
        "/api/auth/register",
        json=_credentials(auth_test_prefix, "csrf"),
        headers={"X-CSRF-Token": csrf_token},
    )
    assert allowed.status_code == 201


def test_me_requires_authentication_and_errors_use_problem_details(client):
    response = client.get("/api/auth/me")
    _assert_problem(response, 401)


def test_invalid_auth_cookie_and_validation_error_use_problem_details(client):
    client.cookies.set("access_token", "not-a-jwt")
    invalid_token = client.get("/api/auth/me")
    _assert_problem(invalid_token, 401)

    client.cookies.clear()
    invalid_request = client.post(
        "/api/auth/register",
        json={"username": "invalid", "password": "do-not-echo-this"},
    )
    _assert_problem(invalid_request, 422)
    assert "do-not-echo-this" not in invalid_request.text


def test_register_rejects_duplicate_username_or_email(client, auth_test_prefix):
    credentials = _credentials(auth_test_prefix, "duplicates")
    assert client.post("/api/auth/register", json=credentials).status_code == 201

    duplicate_email = _credentials(auth_test_prefix, "duplicate-email")
    duplicate_email["email"] = credentials["email"]
    csrf_token = client.cookies.get("csrf_token")
    csrf_headers = {"X-CSRF-Token": csrf_token}
    _assert_problem(
        client.post("/api/auth/register", json=duplicate_email, headers=csrf_headers), 409
    )

    duplicate_username = _credentials(auth_test_prefix, "duplicate-username")
    duplicate_username["username"] = credentials["username"]
    _assert_problem(
        client.post("/api/auth/register", json=duplicate_username, headers=csrf_headers), 409
    )


def test_login_uses_generic_failure_and_clears_rate_limit_after_success(client, auth_test_prefix):
    credentials = _credentials(auth_test_prefix, "login")
    assert client.post("/api/auth/register", json=credentials).status_code == 201
    client.cookies.clear()

    bad_login = client.post(
        "/api/auth/login",
        json={"email": credentials["email"], "password": "wrong-password"},
    )
    _assert_problem(bad_login, 401)
    assert credentials["email"] not in bad_login.text

    login = client.post(
        "/api/auth/login",
        json={"email": credentials["email"], "password": credentials["password"]},
    )
    assert login.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    csrf_headers = {"X-CSRF-Token": client.cookies.get("csrf_token")}
    for _ in range(5):
        _assert_problem(
            client.post(
                "/api/auth/login",
                json={"email": credentials["email"], "password": "wrong-password"},
                headers=csrf_headers,
            ),
            401,
        )
    _assert_problem(
        client.post(
            "/api/auth/login",
            json={"email": credentials["email"], "password": "wrong-password"},
            headers=csrf_headers,
        ),
        429,
    )


def test_login_rate_limit_blocks_after_five_failures(client, auth_test_prefix):
    credentials = _credentials(auth_test_prefix, "rate-limit")
    assert client.post("/api/auth/register", json=credentials).status_code == 201
    client.cookies.clear()
    login_payload = {"email": credentials["email"], "password": "wrong-password"}

    for _ in range(5):
        _assert_problem(client.post("/api/auth/login", json=login_payload), 401)

    limited = client.post("/api/auth/login", json=login_payload)
    _assert_problem(limited, 429)
    assert limited.headers["retry-after"].isdigit()


def test_private_clip_is_visible_to_owner_but_hidden_from_other_users(client, auth_test_prefix):
    owner_credentials = _credentials(auth_test_prefix, "owner")
    owner = client.post("/api/auth/register", json=owner_credentials)
    assert owner.status_code == 201
    clip_id = _insert_private_clip(owner.json()["id"], auth_test_prefix)

    with _new_test_client() as other_client:
        other_credentials = _credentials(auth_test_prefix, "other")
        assert other_client.post("/api/auth/register", json=other_credentials).status_code == 201
        foreign = other_client.get(f"/api/clips/{clip_id}")
        missing = other_client.get(f"/api/clips/{uuid.uuid4()}")
        _assert_problem(foreign, 404)
        _assert_problem(missing, 404)
        assert (foreign.json()["status"], foreign.json()["title"], foreign.json()["detail"]) == (
            missing.json()["status"],
            missing.json()["title"],
            missing.json()["detail"],
        )

    owned = client.get(f"/api/clips/{clip_id}")
    assert owned.status_code == 200
    assert owned.json()["id"] == str(clip_id)


def _insert_private_clip(owner_id, suffix):
    clip_id = uuid.uuid4()
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO clips "
                "(id, author_id, title, source_type, original_lang, target_lang, source_key) "
                "VALUES (:id, :author_id, 'Private test clip', 'anime', 'ja', 'en', :source_key)"
            ),
            {
                "id": clip_id,
                "author_id": owner_id,
                "source_key": f"raw/clips/{suffix}/{clip_id}.mp4",
            },
        )
    engine.dispose()
    return clip_id
