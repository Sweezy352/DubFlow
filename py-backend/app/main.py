import hmac
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.api.clips import router as clips_router
from app.api.complaints import router as complaints_router
from app.api.dub_sessions import router as dub_sessions_router
from app.problems import (
    ProblemDetails,
    http_exception_handler,
    problem_response,
    validation_exception_handler,
)
from app.schemas.auth import HealthResponse
from app.security import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    InvalidAuthToken,
    access_token_user_id,
    is_valid_csrf_token,
)
from app.services.s3 import S3Storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    origins = os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:3000").split(",")
    storage = S3Storage.from_environment()
    storage.configure_cors(origins)
    app.state.storage = storage
    yield


app = FastAPI(title="DubFlow API", lifespan=lifespan)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.include_router(auth_router)
app.include_router(clips_router)
app.include_router(dub_sessions_router)
app.include_router(complaints_router)
app.include_router(admin_router)


def custom_openapi():
    if app.openapi_schema is not None:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
    )
    schema["components"]["schemas"]["ProblemDetails"] = ProblemDetails.model_json_schema(
        ref_template="#/components/schemas/{model}"
    )
    schema["components"]["securitySchemes"] = {
        "accessTokenCookie": {
            "type": "apiKey",
            "in": "cookie",
            "name": ACCESS_COOKIE_NAME,
        }
    }
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi


@app.middleware("http")
async def enforce_csrf(request: Request, call_next):
    if (
        request.url.path.startswith("/api/")
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and ACCESS_COOKIE_NAME in request.cookies
    ):
        try:
            access_token_user_id(request.cookies[ACCESS_COOKIE_NAME])
        except InvalidAuthToken:
            return problem_response(401, "Authentication is required.", request.url.path)
        csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
        csrf_header = request.headers.get("X-CSRF-Token")
        if (
            not is_valid_csrf_token(csrf_cookie)
            or not csrf_header
            or not hmac.compare_digest(csrf_cookie, csrf_header)
        ):
            return problem_response(403, "CSRF token is missing or invalid.", request.url.path)
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "http://localhost:3000").split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


@app.get("/health", response_model=HealthResponse)
def health():
    return {"status": "ok"}
