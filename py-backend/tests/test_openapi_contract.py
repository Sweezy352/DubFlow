import json
from pathlib import Path

from app.main import app

OPENAPI_SNAPSHOT = Path(__file__).parents[2] / "frontend" / "openapi.json"

EXPECTED_OPERATIONS = {
    ("/health", "get"): "health_health_get",
    ("/api/auth/register", "post"): "register_api_auth_register_post",
    ("/api/auth/login", "post"): "login_api_auth_login_post",
    ("/api/auth/me", "get"): "me_api_auth_me_get",
    ("/api/clips", "get"): "list_clips_api_clips_get",
    ("/api/clips/{clip_id}", "get"): "get_clip_api_clips__clip_id__get",
    ("/api/clips/{clip_id}/details", "get"): (
        "get_clip_details_api_clips__clip_id__details_get"
    ),
    ("/api/clips/{clip_id}", "delete"): "delete_clip_api_clips__clip_id__delete",
    ("/api/clips/{clip_id}/publication", "put"): (
        "set_clip_publication_api_clips__clip_id__publication_put"
    ),
    ("/api/clips/upload-url", "post"): "upload_url_api_clips_upload_url_post",
    ("/api/clips/{clip_id}/complete", "post"): "complete_clip_api_clips__clip_id__complete_post",
    ("/api/dub-sessions/{session_id}", "delete"): (
        "delete_dub_session_api_dub_sessions__session_id__delete"
    ),
    ("/api/complaints", "post"): "create_complaint_api_complaints_post",
    ("/api/admin/complaints", "get"): "list_admin_complaints_api_admin_complaints_get",
    ("/api/admin/complaints/{complaint_id}", "get"): (
        "get_admin_complaint_api_admin_complaints__complaint_id__get"
    ),
    ("/api/admin/complaints/{complaint_id}/close", "post"): (
        "close_admin_complaint_api_admin_complaints__complaint_id__close_post"
    ),
    ("/api/admin/moderation/{target_type}/{target_id}", "put"): (
        "moderate_target_api_admin_moderation__target_type___target_id__put"
    ),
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
    assert clip["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipStatusResponse"
    }

    details = paths["/api/clips/{clip_id}/details"]["get"]
    assert details["security"] == [{"accessTokenCookie": []}, {}]
    assert details["parameters"][0]["schema"]["format"] == "uuid"
    assert details["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipDetailResponse"
    }

    library = paths["/api/clips"]["get"]
    assert library["security"] == [{"accessTokenCookie": []}, {}]
    library_params = {param["name"]: param for param in library["parameters"]}
    assert set(library_params) == {"source_type", "limit", "offset"}
    library_responses = library["responses"]["200"]
    assert library_responses["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipLibraryResponse"
    }

    publication = paths["/api/clips/{clip_id}/publication"]["put"]
    assert publication["security"] == [{"accessTokenCookie": []}]
    assert publication["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipPublicationRequest"
    }
    assert publication["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipPublicationResponse"
    }

    clip_delete = paths["/api/clips/{clip_id}"]["delete"]
    assert clip_delete["security"] == [{"accessTokenCookie": []}]
    assert clip_delete["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ClipDeleteResponse"
    }
    for status in ("401", "403", "404", "409", "503"):
        assert status in clip_delete["responses"]

    dub_delete = paths["/api/dub-sessions/{session_id}"]["delete"]
    assert dub_delete["security"] == [{"accessTokenCookie": []}]
    assert dub_delete["responses"]["204"]
    for status in ("401", "403", "404", "409", "503"):
        assert status in dub_delete["responses"]

    complaint_create = paths["/api/complaints"]["post"]
    assert complaint_create["security"] == [{"accessTokenCookie": []}]
    assert complaint_create["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ComplaintCreateRequest"
    }
    for status in ("200", "201"):
        assert complaint_create["responses"][status]["content"]["application/json"][
            "schema"
        ] == {"$ref": "#/components/schemas/ComplaintReceipt"}
    for status in ("401", "403", "404", "422", "429"):
        assert status in complaint_create["responses"]

    admin_complaints = paths["/api/admin/complaints"]["get"]
    assert admin_complaints["security"] == [{"accessTokenCookie": []}]
    assert admin_complaints["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AdminComplaintListResponse"
    }
    admin_detail = paths["/api/admin/complaints/{complaint_id}"]["get"]
    assert admin_detail["security"] == [{"accessTokenCookie": []}]
    assert admin_detail["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AdminComplaintResponse"
    }
    admin_close = paths["/api/admin/complaints/{complaint_id}/close"]["post"]
    assert admin_close["security"] == [{"accessTokenCookie": []}]
    assert admin_close["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ComplaintCloseRequest"
    }
    moderation = paths["/api/admin/moderation/{target_type}/{target_id}"]["put"]
    assert moderation["security"] == [{"accessTokenCookie": []}]
    assert moderation["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ModerationRequest"
    }
    assert moderation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ModerationResponse"
    }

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
    for request_schema in (
        "ClipPublicationRequest",
        "ComplaintCreateRequest",
        "ComplaintCloseRequest",
        "ModerationRequest",
    ):
        assert schemas[request_schema]["additionalProperties"] is False
    for response_schema in (
        "ClipSummary",
        "ClipDetailResponse",
        "ClipLibraryResponse",
        "PublicDubSummary",
        "ComplaintReceipt",
        "AdminComplaintResponse",
        "ModerationResponse",
    ):
        properties = set(schemas[response_schema]["properties"])
        assert not properties & {
            "source_key",
            "video_key",
            "thumbnail_key",
            "result_video_key",
            "background_audio_key",
            "vocals_audio_key",
            "object_key",
        }


def test_committed_openapi_snapshot_matches_the_application_schema():
    exported = json.loads(OPENAPI_SNAPSHOT.read_text(encoding="utf-8"))
    assert exported == app.openapi()
