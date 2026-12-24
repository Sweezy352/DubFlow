import json
from pathlib import Path

from app.main import app

OPENAPI_SNAPSHOT = Path(__file__).parents[2] / "frontend" / "openapi.json"

EXPECTED_OPERATIONS = {
    ("/health", "get"): "health_health_get",
    ("/api/auth/register", "post"): "register_api_auth_register_post",
    ("/api/auth/login", "post"): "login_api_auth_login_post",
    ("/api/auth/me", "get"): "me_api_auth_me_get",
    ("/api/clips/{clip_id}", "get"): "get_clip_api_clips__clip_id__get",
    ("/api/clips/upload-url", "post"): "upload_url_api_clips_upload_url_post",
    ("/api/clips/{clip_id}/complete", "post"): "complete_clip_api_clips__clip_id__complete_post",
}


def test_openapi_lists_every_current_http_endpoint():
    schema = app.openapi()
    operations = {
        (path, method): operation["operationId"]
        for path, path_item in schema["paths"].items()
        for method, operation in path_item.items()
        if method in {"get", "post", "put", "patch", "delete"}
    }

    assert operations == EXPECTED_OPERATIONS


def test_openapi_documents_problem_details_for_error_responses():
    schema = app.openapi()
    problem_ref = {"$ref": "#/components/schemas/ProblemDetails"}

    assert "ProblemDetails" in schema["components"]["schemas"]
    for path_item in schema["paths"].values():
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            for status, response in operation["responses"].items():
                if status.isdigit() and int(status) >= 400:
                    assert response["content"]["application/problem+json"]["schema"] == problem_ref


def test_openapi_describes_cookie_auth_and_endpoint_contracts():
    schema = app.openapi()
    cookie_scheme = schema["components"]["securitySchemes"]["accessTokenCookie"]
    assert cookie_scheme == {
        "type": "apiKey",
        "in": "cookie",
        "name": "access_token",
    }

    paths = schema["paths"]
    registration = paths["/api/auth/register"]["post"]
    assert registration["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/RegisterRequest"
    }
    assert registration["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/UserResponse"
    }
    assert "Set-Cookie" in registration["responses"]["201"]["headers"]

    login = paths["/api/auth/login"]["post"]
    assert "Retry-After" in login["responses"]["429"]["headers"]
    assert login["responses"]["200"]["headers"]["Set-Cookie"]

    me = paths["/api/auth/me"]["get"]
    assert me["security"] == [{"accessTokenCookie": []}]

    clip = paths["/api/clips/{clip_id}"]["get"]
    assert clip["security"] == [{"accessTokenCookie": []}, {}]
    assert clip["parameters"][0]["schema"]["format"] == "uuid"

    upload_url = paths["/api/clips/upload-url"]["post"]
    assert upload_url["security"] == [{"accessTokenCookie": []}]
    assert upload_url["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/UploadUrlRequest"
    }
    assert upload_url["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/UploadUrlResponse"
    }
    assert upload_url["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/UploadUrlResponse"
    }
    assert "Retry-After" in upload_url["responses"]["429"]["headers"]

    complete = paths["/api/clips/{clip_id}/complete"]["post"]
    assert complete["security"] == [{"accessTokenCookie": []}]
    assert complete["parameters"][0]["schema"]["format"] == "uuid"
    complete_request_schema = complete["requestBody"]["content"]["application/json"]["schema"]
    assert {"$ref": "#/components/schemas/CompleteClipRequest"} in complete_request_schema["anyOf"]
    assert complete["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipStatusResponse"
    }

    schemas = schema["components"]["schemas"]
    assert schemas["UploadUrlRequest"]["additionalProperties"] is False
    assert schemas["CompleteClipRequest"]["additionalProperties"] is False
    assert schemas["CompletePart"]["required"] == ["part_number", "etag"]
    assert set(schemas["SingleUploadInfo"]["required"]) == {
        "kind",
        "url",
        "content_type",
        "expires_in",
    }
    assert set(schemas["MultipartUploadInfo"]["required"]) == {
        "kind",
        "upload_id",
        "content_type",
        "part_size",
        "part_count",
        "parts",
        "expires_in",
    }


def test_committed_openapi_snapshot_matches_the_application_schema():
    exported = json.loads(OPENAPI_SNAPSHOT.read_text(encoding="utf-8"))
    assert exported == app.openapi()
