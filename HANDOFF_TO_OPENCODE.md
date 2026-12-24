# OpenCode handoff

## T1.1 — Direct clip upload, completion, and status (F1)

**Priority:** implement this task only. Do not start T1.2, T1.3, T2.x, frontend UI, or other roadmap work. Do not commit or push.

**Dependencies:** T0.0–T0.4 are complete. Before editing, read `SKILL.md`, sections 2.1–2.4 and F1 in `SPEC.md`, T1.1 in `PLAN.md`, and the current `OPENCODE_REPORT.md`. Preserve any existing user changes.

**Goal:** implement the F1 API lifecycle for creating a clip upload, uploading media directly to Garage/S3, confirming it, queuing processing exactly once, and reading authorized status. Media bytes must never pass through FastAPI.

### Existing code and reuse

- FastAPI routers are in `py-backend/app/api/`; current clip status route is in `app/api/clips.py`.
- SQLAlchemy tables/models and initial Alembic migration already define `User`, `Clip`, `Clip.status`, `Clip.source_key`, `Clip.sha256`, `Clip.is_public`, and related metadata. Add a new Alembic migration only if the implementation genuinely requires a schema change; do not edit the initial migration.
- Reuse `app.db`, the shared current-user dependency, RFC 9457 helpers in `app.problems`, and existing typed response schemas.
- Reuse `app.services.s3.S3Storage` methods: `presigned_put`, `create_multipart_upload`, `presigned_upload_part`, `complete_multipart_upload`, `head_object`, `delete_object`. Add narrowly scoped service methods only if needed.
- Reuse `app.workers.tasks.enqueue_clip_processing` for the Celery queue handoff. The processing task is intentionally a stub until later T2 tasks; do not implement ML/FFmpeg processing here.
- `make openapi` exports the current OpenAPI document to `frontend/openapi.json`; its snapshot-drift test and frontend mocks already exist.

### Scope and API behavior

Implement these F1 operations. Keep request/response field names consistent with `SPEC.md`, the current OpenAPI snapshot, and existing conventions; document any necessary additions such as the multipart upload ID.

1. `POST /api/clips/upload-url`
   - Require an authenticated user and the existing CSRF protection. Return RFC 9457 `401`/`403` errors as appropriate.
   - Accept metadata only: `filename`, `content_type`, `file_size`, `sha256`, `title`, `source_type`, `original_lang`, `target_lang`, `is_public`. Do not accept `UploadFile`, raw bytes, or a media body.
   - Validate filename extension against `mp4`, `webm`, `mkv` (case-insensitive); accept only the corresponding explicitly supported video MIME types. Reject malformed, empty, unsupported, or inconsistent metadata with `application/problem+json`. Do not use the submitted filename as an object key or filesystem path.
   - Validate positive size up to the confirmed 1 GiB limit, a 64-character hexadecimal SHA-256 hint, non-empty title, `source_type` in `anime/movie/game`, `original_lang` in `ja/en/ru/ko/zh`, and `target_lang` in `ru/en`. Keep request schemas strict (reject unknown fields). Do not rely on client-provided hash as proof of uploaded content.
   - Generate clip UUID and S3 object key on the server, following `raw/clips/{clip_id}/{uuid}.{ext}`. Persist only the object key in the database; never persist presigned URLs or expose the secret-bearing Garage configuration.
   - For files up to and including 100 MB, create an `uploading` clip and return one presigned PUT URL with the configured 15-minute TTL and the required content type.
   - For files larger than 100 MB, initialize S3 Multipart and return enough information for the client to upload the file as 8 MB parts and confirm each part by part number and ETag. Use the existing service; do not proxy part bytes through FastAPI. Multipart completion input must carry the upload ID and the submitted ordered `(part_number, ETag)` values. Do not invent a new upload route unless the documented one-call response cannot safely support the required flow; if a new API operation is truly needed, add it to OpenAPI, mocks, tests, and report it explicitly.
   - Enforce the confirmed quota of 10 new upload reservations per user per UTC calendar day. Count a reservation once, do not charge deduplication suggestions or repeat completion calls, and make the check/insert safe under concurrent requests. Do not weaken or bypass the quota on validation or storage failures. Return a problem response with an appropriate client status when the quota is exceeded.
   - Deduplication is only a suggestion based on the client hash hint. A matching ready clip may be returned/suggested only when it is owned by the requester or is public. A match to someone else’s private clip must be indistinguishable from no visible match: do not return its ID, title, author, status, or existence. Do not make a client hash authoritative or skip later worker-side hashing.

2. `POST /api/clips/{clip_id}/complete`
   - Require authentication, CSRF, UUID validation, and ownership. A foreign or nonexistent clip must return the same `404` problem shape; never allow confirmation by another user.
   - For a normal upload, call S3 `HEAD` on the server-generated object key. For multipart, complete the upload using the validated submitted upload ID and ordered parts, then call `HEAD`.
   - Compare actual object size and `Content-Type` with the metadata stored for the clip. If an existing completed object does not match, delete that object as specified, return a problem response, and do not enqueue processing. Do not turn missing object / failed S3 operations into a successful response.
   - Only an `uploading` clip whose S3 object passed validation may transition to `processing` and be enqueued. Use a transaction/conditional transition or row lock so concurrent completion requests cannot enqueue duplicate processing tasks. Repeated completion after a successful transition must be idempotent and must not enqueue again.
   - Handle S3, DB, and Redis/Celery failures explicitly. Never return success-shaped data if enqueueing failed. Make the state and retry behavior safe if the queue handoff fails; do not silently leave a permanently `processing` clip with no task. If the current schema/queue setup cannot meet this safely without a durable outbox or another architectural decision, document the concrete failure window in the report and stop for review rather than silently adding broad infrastructure or changing unrelated schema.
   - Return a typed response consistent with the new status (`processing`) and OpenAPI contract. Do not return object keys or signed URLs from this endpoint.

3. `GET /api/clips/{clip_id}`
   - Keep the existing route and response contract compatible.
   - Owner may read their clip status in any lifecycle state. A guest or another user may see only public, ready clips. Other private, non-ready, and nonexistent clips return equivalent `404` Problem Details so existence/status is not leaked.
   - Do not expose source/object keys, signed URLs, credentials, or internal exception text. Return `id`, `title`, `status`, `duration_ms`, and `error_message` as currently modeled.

### Required TDD and tests

1. First add tests and run them red for absent upload/complete behavior. The red reason must be missing routes/behavior, not syntax, import, lock, or unavailable services. Do not change or remove existing tests.
2. Use real PostgreSQL, Redis, and Garage in integration tests via the existing infrastructure and environment fixtures. Keep tests deterministic and clean their created rows/objects/multipart uploads even on failure.
3. Cover at least:
   - authenticated-only upload reservation; CSRF enforcement; malformed payload, invalid extension/MIME mismatch, bad hash, invalid enum/language, zero/oversized size, bad title;
   - regular upload returns a presigned PUT URL and metadata only, correct 15-minute expiry/content type, server-generated non-user-derived key, and no media bytes are sent to FastAPI;
   - multipart path just above the 100 MB threshold, expected part count/8 MB part sizing, per-part signing, valid ordered ETags, invalid/missing/duplicate/out-of-order parts and upload ID handling;
   - quota: 10 accepted reservations, 11th rejected, dedup suggestion does not consume quota, concurrent reservations cannot exceed the limit; choose dates with explicit UTC timestamps rather than depending on local timezone;
   - visible dedup match (own/public ready), hidden foreign private match gives no identifiable information, and client-provided hash is treated only as a hint;
   - completion rejects unauthenticated/CSRF-invalid/foreign/nonexistent callers, missing S3 object, wrong size and wrong content type; mismatched existing object is deleted and no task is queued;
   - successful regular and multipart completion validate with HEAD, persist processing status, and enqueue exactly one task; repeat and concurrent complete calls enqueue no duplicate;
   - queue/S3 failure does not yield success-shaped responses or corrupt the retryable clip lifecycle;
   - GET status is available to owner, public-ready clip to guest/other user, and private/non-ready/unknown clip consistently returns 404.
4. Assert HTTP status, `application/problem+json` media type, and stable RFC 9457 fields on errors. Do not assert unstable stack traces or exact external-service messages.
5. Update OpenAPI docs and `frontend/openapi.json` using `make openapi`; extend OpenAPI snapshot tests and frontend mock API/tests for upload-url, complete, success and Problem Details error shapes. Do not build UI.
6. Run targeted test modules first, then `make test`. Before every long run, update `PROGRESS.md`. Record actual command, exit result, pass/fail counts, warnings, and any unrun checks in `OPENCODE_REPORT.md` and `PROGRESS.md`.

### Boundaries and stop conditions

- Do not implement the T2 processing pipeline, T1.3 cleanup, library pagination/publication/deletion, reports/admin, frontend screens, or any unrelated refactor.
- Do not add a dependency unless the implementation requires it; if one is needed, pin it in `pyproject.toml` and update `uv.lock`.
- Do not change `SPEC.md` without explicit authorization. If a necessary behavior is underspecified (MIME mapping, response shape, dedup interaction, or a schema/outbox change), state the exact ambiguity and stop for user input instead of silently choosing a product behavior.
- Do not log request passwords, full presigned URLs, multipart upload IDs, Authorization/cookie values, or secret environment values. Tests and reports must redact signed URLs and credentials.
- Do not commit or push.

### Report requirements

Append a `T1.1 rev 1` entry to `OPENCODE_REPORT.md`, including:

- status `IMPLEMENTED` (do not mark `ACCEPTED`; acceptance is for review);
- concise implementation summary and exact changed-file list;
- TDD red command and the functional failure reason;
- targeted and full test/lint/build commands with exit codes, totals, warnings, and skips;
- Garage validation details (presigned PUT/Multipart, HEAD mismatch cleanup) without signed URL or secrets;
- quota, dedup visibility, concurrent/idempotent completion results;
- any scope decision, unresolved behavior, limitation, or known issue.

Then update the report index with T1.1 rev 1. Leave the worktree uncommitted and do not begin another PLAN task.
