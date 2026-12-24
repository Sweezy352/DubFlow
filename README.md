# DubFlow development

Run `make test` from a clean checkout. It generates an ignored `.env` with
fresh local-only credentials, starts PostgreSQL, Redis, and Garage, runs the
backend tests, then the frontend tests and linter. Docker Compose is preferred;
rootless Podman Compose is used when Docker is unavailable, starting its user
socket if needed. The pinned Node.js runtime is downloaded from nodejs.org and
SHA-256 verified on first run. Install Python 3 and uv 0.14.0 first.

`scripts/bootstrap_env.py` creates the ignored `.env` with fresh local
credentials on the first `make test` or `make infra-up`. `.env.example` is
reference only and must not be copied to `.env`.

The service images are pinned to PostgreSQL 19.0, Redis 8.10.0, and Garage
2.6.0.
FFmpeg is pinned to 9.1 in the optional `media-tools` profile:
`docker compose --profile media-tools run --rm ffmpeg`.

To keep the services running without running tests, use `make infra-up`.
Stop them with `make infra-down`. The local Garage endpoint is
`http://localhost:3900`; its randomly generated development credentials are
stored in the ignored `.env`.

Run the API with `make api` and a Celery worker with `make worker`; both start
the local dependencies and load `.env`. The default Celery task limits are a
300-second soft limit and a 330-second hard limit. Model-specific limits are
defined with the ML pipeline tasks.

The current API OpenAPI snapshot is `frontend/openapi.json`. After installing
the backend and frontend dependencies, run `make openapi` to refresh it.
Contract tests fail if the snapshot no longer matches FastAPI's routes.

The backend environment is pinned to Python 3.14.11 using `uv.lock`; the
frontend runtime is pinned to Node.js 26 LTS using `.nvmrc`, with exact npm
dependencies in `package-lock.json`, Vitest for tests, and Biome 2.6.12 for
linting. The optional `ml` dependency group is locked but is not installed by
the normal development test command.

The backend lock targets Linux, Windows, and Apple Silicon macOS. Intel macOS
cannot resolve the current Demucs and pyannote.audio requirements together:
Demucs caps Torch below 2.3 there, while pyannote.audio requires Torch 2.8 or
newer.

The short media fixture under `py-backend/tests/fixtures/` is generated from
an original synthetic voice and includes its speech annotation.
