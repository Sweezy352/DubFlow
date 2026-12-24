# OpenCode handoff

## T1.2 — Scene library, scene details, publication, deletion, and reports (F5)

**Priority:** prepare for and implement T1.2 only. Do not start T1.3, T2.x, T3.x, frontend UI, or unrelated roadmap work. Do not commit or push.

**Dependencies:** T0.0–T0.4 and T1.1 are complete/reviewed. Before any work, read `SKILL.md`, SPEC sections 2.1–2.4 and F5, T1.2 in `PLAN.md`, the T1.1 section of `OPENCODE_REPORT.md`, and this handoff. Preserve all pre-existing worktree changes.

**Mandatory user-decision gate:** before creating tests or changing code, ask the user to define the complaint and administrator-moderation requirements, as previously deferred. Ask at minimum:

- Who may submit a complaint, about which objects (clip, dub, or both), and what fields/reason categories are required?
- What should duplicate/repeated complaints do, and should reporters receive a status or resolution history?
- How is an administrator identified/authorized, and what actions are permitted (hide/unhide scene, hide dub, review/resolve/ignore complaint)?
- Should moderation actions be reversible, and what audit trail is required?
- Are notifications, rate limits, or complaint-retention periods required?

Do not silently choose product policy, create admin privileges/roles, or implement a partial complaint workflow. Stop after asking and wait for the user's answer. Once clarified, record only confirmed decisions in `PROGRESS.md`; if a needed schema/API/product behavior remains unresolved, ask before coding. Do not edit `SPEC.md` without explicit permission.

**Goal after the gate:** implement F5 backend API behavior for public library discovery, scene details and visible ready dubs, owner publication/deletion, and only the complaint/moderation behavior explicitly confirmed by the user. Keep private and non-ready content hidden from unauthorized callers. Do not implement UI or dub-session creation.

### Existing code and reuse

- Current routes are in `py-backend/app/api/`; `app/api/clips.py` already provides `GET /api/clips/{clip_id}` with owner/private and public-ready visibility rules, plus T1.1 upload endpoints. Preserve existing behavior and response fields.
- SQLAlchemy models are in `py-backend/app/models.py`: `Clip`, `ClipSegment`, `ClipTranslation`, `DubSession`, `DubTake`, and `User`. Review constraints and FK deletion behavior before designing deletes. Clip-to-session FK is `RESTRICT`; session deletion cascades takes; clip deletion cascades segments/translations; take audio and session result objects live in S3 and require explicit cleanup.
- Reuse authentication dependencies, `get_optional_user`, DB session helpers, RFC 9457 helpers in `app.problems`, and existing typed schema conventions. Mutating API endpoints must follow current cookie auth and CSRF behavior.
- `app.services.s3.S3Storage` provides `presigned_get(key, expires_in=3600)` and `delete_object(key)`. Sign only server-owned keys after authorization; never return raw keys or expose links for unauthorized/private/non-ready data.
- Existing list ordering/indexes and policy in SPEC: public catalog requires `is_public=true AND status='ready'`, filter by `source_type`, page size defaults to 20/max 100, newest first (`created_at DESC, id DESC`). Public dub sessions likewise require `is_public=true AND status='ready'`.
- T1.1's `/api/clips/{clip_id}` currently returns only status fields. Keep its existing fields and authorization semantics compatible while adding scene detail only if needed; avoid a conflicting route shape. If a distinct detail or media-link endpoint is needed, choose a minimal REST-consistent path and document it in OpenAPI and the report.
- `make openapi` updates `frontend/openapi.json`; frontend contracts/mocks/tests are part of API contract maintenance, but no visual UI work belongs in this task.
- Current `users` schema has no administrator role. Do not infer admin authorization from username, email, an environment-provided ID, or caller-supplied flags. Design/implement admin authorization only after the user confirms the model; add DB migration only if required and only as a new Alembic revision.

### Scope and API behavior

Keep contracts small, typed, strict, and consistent with existing conventions. Route names below are functional requirements, not permission to create multiple redundant endpoints. Preserve compatibility with current T1.1 routes.

1. **Public scene library**
   - Add a paginated list of only public, `ready` clips. Support the specified `source_type` filter and confirmed pagination (`limit`/`offset` or existing equivalent, default 20, maximum 100). Stable order is newest first with UUID tie-break.
   - A guest may browse public ready scenes. Authentication may be optional if consistent with existing dependencies; private/processing/failed clips must never appear in results, totals, filters, or pagination metadata.
   - Validate bounds and filter values; return RFC 9457 `application/problem+json` for invalid query input. Do not use a count/query that leaks hidden rows.
   - Return only fields needed by library cards. Never include source/object keys, signed URLs, internal error details, or private metadata.

2. **Scene details and public dubs**
   - A scene detail response may be viewed by its owner in any lifecycle state. Other callers, including guests, may view only public ready clips; private/non-ready/unknown IDs must have equivalent 404 Problem Details.
   - The detail surface should include public ready dub summaries only (`is_public=true AND status='ready'`) and must not reveal private, non-ready, or otherwise unauthorized dub sessions. Do not leak users' private information.
   - If the task issues presigned GET URLs, generate them only after the same resource-level authorization check. Expose only required media links (processed scene video/thumbnail and public ready dub result as applicable); do not return internal `object_key`s. Follow the configured 1-hour GET TTL from SPEC. Never sign source uploads for an unauthorized caller.
   - Keep response data useful to the later T3 session-creation flow, but do not implement `POST /api/dub-sessions`, takes, recording, or rendering.

3. **Publication**
   - Only the clip owner may change `is_public`; require authentication and CSRF. Validate the clip exists and is owned by the caller, using the repository's non-disclosure convention for foreign IDs.
   - Publish only when the clip is in a state allowed by F5 (public discovery is ready-only; do not make a non-ready clip visible by changing the flag). If SPEC does not settle whether toggling publication is permitted for non-ready clips, ask the user before choosing.
   - Tests must prove a publication change updates list/detail visibility without making private dubs visible.

4. **Owner deletion of a dub/session**
   - Only the `DubSession.user_id` owner may delete that session. A clip owner is not thereby authorized to delete another user's session.
   - Delete the session's result video object, if any, and every associated `DubTake.audio_key`, then delete the session row (takes cascade). Do not delete the underlying clip, segments, translations, or another session's objects.
   - Handle missing S3 objects idempotently if the S3 service returns a recognized not-found error; surface other storage failures as RFC 9457 errors. Do not claim deletion succeeded when DB/S3 state is uncertain. Avoid broad exception swallowing.

5. **Owner deletion of a clip**
   - Only the clip owner may request deletion. If any session on the clip belongs to a different user, follow the confirmed F5 rule exactly: do not delete the clip, its rows, or any objects; set `is_public=false` so it is hidden from the library, and return a clear success response indicating it was hidden rather than physically removed. Preserve every user's dub/session data.
   - Treat all foreign sessions conservatively as foreign dubs unless the user clarifies otherwise; do not cascade-delete other users' content.
   - If there are no foreign sessions, delete owned dependent dub sessions/takes according to the FK model and remove all known S3 objects for the clip and its owned sessions (source, processed video/audio/thumbnail, session results, take audio), then remove DB rows in an order compatible with FK constraints. Build the object-key list from DB columns only, deduplicate it, and never accept keys from the request.
   - S3 and PostgreSQL cannot share a transaction. Before implementation, inspect and state the failure semantics. Prefer a sequence that never reports success while required DB/object deletion failed. If robust behavior would require an outbox/tombstone or other schema/architecture change, stop and ask instead of silently adding broad infrastructure. Tests should exercise partial storage failure and retry behavior.
   - A future T1.3 quota note exists: upload quota currently counts `clips` rows. If physical deletion removes a same-day reservation, it can free quota. Do not silently modify the quota mechanism in T1.2; preserve an auditable reservation or stop and ask for a policy decision if deletion would violate the confirmed daily cap.

6. **Complaints and moderation (only after the user gate)**
   - Implement exactly the confirmed complaint subjects, fields/reason choices, duplicate behavior, visibility, statuses, retention, authorization, moderation actions and audit requirements.
   - Do not expose complaint records or reporter identity to unrelated users. Do not disclose private clip/dub existence through complaint responses. Enforce server-side authorization on every admin action.
   - If schema changes are needed, add an Alembic migration and ORM models/constraints/indexes with upgrade/downgrade coverage. Do not edit the initial migration.
   - Add abuse protections only as confirmed or already required by existing patterns; do not invent rate limits, notifications, or moderation outcomes.

### Required TDD and tests

1. **Do not begin until the complaint/admin decision gate is answered.** Afterward, write tests first and run them red for absent F5 behavior. Red must fail because the endpoint/behavior is missing, not due to imports, syntax, or unavailable services. Do not weaken/delete existing tests.
2. Use real PostgreSQL, Redis if the chosen behavior needs it, and Garage for S3 object signing/deletion integration tests through existing infrastructure/fixtures. Keep tests deterministic and clean created rows, objects, and sessions even on failure.
3. Cover at minimum:
   - library returns only public ready clips; `source_type` filter, default/max pagination, invalid bounds/filter, stable newest-first ordering and correct visible-only pagination;
   - private, failed, uploading, processing, unknown clips are not disclosed in list, detail, totals, or public dub summaries;
   - owner can see own private/non-ready detail; guest/other users can see only public ready scenes; equivalent 404 RFC 9457 shape for private and missing IDs;
   - only public ready dub sessions appear in scene details; private/non-ready foreign sessions remain hidden;
   - any presigned GET URLs are usable against Garage for authorized object(s), have the expected configured expiry, and are absent for unauthorized resources; assert that keys and secrets do not leak;
   - only owner can publish/unpublish; CSRF and authentication are enforced; publication impacts list/detail visibility as specified;
   - only session owner can delete a dub; foreign owner/guest/missing ID authorization behavior is non-disclosing; S3 result/take objects and rows are removed without affecting clip or other sessions;
   - clip deletion with foreign sessions only unpublishes/hides and preserves clip + all S3 objects + all users' sessions/takes; clip deletion without foreign sessions removes all intended rows/objects and respects FK policy;
   - S3 partial failures and retry semantics do not produce false success or delete unrelated objects;
   - complaint create/read/moderate paths exactly match user-confirmed policy, with unauthorized admin and privacy/isolation cases; don't add tests for unconfirmed product behavior.
4. Assert status, `application/problem+json`, stable RFC 9457 fields, and equivalent not-found responses where required. Do not assert unstable stack traces or external error text.
5. Extend backend OpenAPI contract tests, then run `make openapi`; update frontend types/mocks and contract tests for the implemented routes/responses/errors. No frontend UI.
6. Run targeted tests first, then `make test`. Before every long command, update `PROGRESS.md`. Record actual commands, exit codes, totals, warnings, skips and unrun checks in `OPENCODE_REPORT.md` and `PROGRESS.md`.

### Boundaries and stop conditions

- Until the user answers the complaint/admin gate: do not write tests, code, migrations, route contracts, or product policy for T1.2. Ask the questions and wait.
- Do not implement T1.3 cleanup, T1.1 upload changes, T3 session creation/takes, ML processing, UI, or unrelated refactors.
- Do not change `SPEC.md` without explicit authorization. If F5's expected media links, non-ready publication behavior, clip/dub deletion implications, quota semantics, or a required cross-system deletion guarantee remain ambiguous, state the exact choice and stop for user input.
- Do not add dependencies unless required. Pin any necessary dependency in the right manifest and lock file.
- Do not log passwords, tokens, cookies, signed URLs, S3 keys that include sensitive identifiers, complaint contents beyond test fixtures, or secret environment values. Reports must redact URLs and credentials.
- No commit or push.

### Report requirements

Append a `T1.2 rev 1` entry to `OPENCODE_REPORT.md` including:

- status `IMPLEMENTED` (do not mark `ACCEPTED`; acceptance is for review);
- the user's confirmed complaint/admin decisions (no sensitive personal complaint data), concise implementation summary, exact changed-file list and migration details;
- TDD red command and functional failure reason;
- targeted/full test, lint, type-check, build commands with exit codes, counts, warnings and skips;
- library visibility/filter/pagination results, publication access results, signed GET authorization/TTL results, deletion and S3 failure/retry behavior;
- all unresolved decisions, limitations, and known issues (including quota-on-delete semantics if not resolved).

Update the report index and `PROGRESS.md`. Leave the worktree uncommitted; do not start another PLAN task.
