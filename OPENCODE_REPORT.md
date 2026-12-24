# OPENCODE_REPORT.md

## Индекс задач

| Task-ID | rev | status | review | Краткий итог |
|---|---|---|---|---|
| H-01 | 1 | ACCEPTED | ACCEPTED | Исправлен CI (генерация `.env` через `scripts/bootstrap_env.py`), синхронизированы README/PROGRESS, добавлены swap-паттерны в `.gitignore`; clean-snapshot `make test` прошёл, commit не создан. |
| H-02 | 1 | ACCEPTED | ACCEPTED | Ruff I001 (3 fixed) и format выполнены; E501 в `test_database_schema.py` устранён переносом строки без изменения SQL; целевой `ruff check` — All checks passed. |
| H-03 | 1 | ACCEPTED | ACCEPTED | Полный `make test` из корня прошёл: Ruff, pytest 8 passed, Vitest 1 passed, Biome, TypeScript, Next build. Коммит не создавался. |
| H-04 | 1 | ACCEPTED | ACCEPTED | T0.2: Ruff I001 (1 fixed), format (`2 files reformatted, 2 files left unchanged`), целевой `ruff check` — All checks passed; поведение не менялось. |
| H-05 | 1 | ACCEPTED | ACCEPTED | Полный `make test` из корня прошёл: Ruff, pytest 16 passed (1 warning Starlette), Vitest 1 passed, Biome, TypeScript, Next build. Коммит не создавался. |
| T1.1 | 1 | IMPLEMENTED | REVIEWED | Direct clip upload-url/complete/status, multipart flow, UTC quota, dedup visibility, migration 0002, OpenAPI/frontend mocks; review correction: client SHA-256 hint is no longer persisted as trusted `clips.sha256`. |
| T1.2 | 1 | IMPLEMENTED | REVIEWED | F5 library/details/publication, safe owner deletion (dub/clip, S3 idempotency, retry, quota reservations), complaints/moderation/admin audit, `users.is_admin` CLI, migration 0003, OpenAPI/frontend contracts/mocks; review fix suppresses internal error text in public scene details. |

## Детальный блок

### T1.1, rev 1

- **status:** IMPLEMENTED
- **review:** REVIEWED
- **Review correction:** upload-url previously persisted the client-supplied SHA-256 hint into `clips.sha256`, which SPEC reserves for a trusted worker-computed hash. Regression tests failed before the correction and pass after removing that assignment. The hint is still used only for the immediate visibility-aware dedup suggestion; no migration is needed. The post-correction full `make test` passed (40 pytest, 4 Vitest; Ruff, Biome, TypeScript, and Next build succeeded).
- **Краткое резюме реализации:**
  - Добавлены `POST /api/clips/upload-url` и `POST /api/clips/{clip_id}/complete` с cookie-auth, существующей CSRF-защитой, строгими Pydantic-схемами, RFC 9457 Problem Details и `Retry-After` для 429; `GET /api/clips/{clip_id}` сохранил контракт, владелец видит любой статус, остальные — только публичные `ready` клипы.
  - Single upload: сервер генерирует `clip_id` и ключ `raw/clips/{clip_id}/{uuid}.{ext}`, создаёт `uploading` clip, возвращает presigned PUT URL с TTL 900s и `content_type`; байты в FastAPI не передаются.
  - Multipart upload для файлов >100 MB: `create_multipart_upload`, части по 8 MB, presigned URL на каждую часть, ответ содержит `upload_id` и массив `(part_number, url)`; complete принимает `upload_id` и упорядоченные `(part_number, etag)`, проверяет полноту/порядок/уникальность и завершает загрузку в Garage.
  - Complete проверяет владельца и UUID, делает S3 `HEAD`, сравнивает `ContentLength` и `ContentType` с сохранёнными метаданными, удаляет несовпавший объект и возвращает 409 без постановки задачи; при отсутствии объекта возвращает 409.
  - Переход `uploading -> processing` и enqueue выполняются под блокировкой строки клипа; повторный/параллельный complete идемпотентно возвращает `processing` и не создаёт дубль задачи. Ошибка enqueue/S3/БД возвращает 503 и не оставляет success-shaped ответа; при ошибке enqueue транзакция откатывается в `uploading`.
  - Квота — 10 резервирований на пользователя за UTC-календарный день; проверка и вставка сериализуются блокировкой строки пользователя, считаются только строки `clips`, dedup-подсказки и повторный complete квоту не расходуют.
  - Dedup — только подсказка по `sha256`: возвращается для собственного или публичного `ready` клипа; чужой приватный клип и отсутствие совпадения неразличимы. Подтверждён флаг `force_upload` для создания нового резервирования даже при наличии подсказки.
  - Новая миграция `0002_clip_upload_metadata` добавляет nullable `clips.source_content_type` и `clips.source_size_bytes` с check-ограничением размера; initial migration и `SPEC.md` не изменялись.
- **Логи выполнения:**
  1. Red-этап TDD (до реализации routes):
     - команда: `set -a; . ./.env; set +a; cd py-backend && uv run --locked pytest tests/integration/test_clip_upload.py -q`
     - exit code: `1`
     - результат: `13 failed`; первый же `POST /api/clips/upload-url` вернул `405 Method Not Allowed`; новые upload/complete routes и поведение отсутствовали.
  2. Реализация и targeted backend:
     - команда: `set -a; . ./.env; set +a; cd py-backend && uv run --locked pytest tests/integration/test_clip_upload.py tests/integration/test_database_schema.py -q`
     - exit code: `0`
     - результат: `17 passed, 1 warning in 6.45s`; warning — известный `StarletteDeprecationWarning` про `httpx` в TestClient.
  3. Ruff targeted:
     - команда: `cd py-backend && uv run --locked ruff check app/api/clips.py app/schemas/clips.py app/models.py app/problems.py alembic/versions/0002_clip_upload_metadata.py tests/integration/test_clip_upload.py tests/test_openapi_contract.py && uv run --locked ruff format --check ...`
     - exit code: `0`
     - результат: `All checks passed!`; `7 files already formatted`.
  4. OpenAPI:
     - команда: `make openapi`
     - exit code: `0`
     - результат: `frontend/openapi.json` обновлён, Biome отформатировал snapshot; контрактные backend tests — `4 passed`.
  5. Targeted frontend contracts:
     - команда: `cd frontend && npm test -- --run src/openapi-contract.test.ts`
     - exit code: `0`
     - результат: `1 passed` (3 tests), включая upload-url, complete, multipart, success и Problem Details.
  6. Полный прогон (перед запуском обновлён `PROGRESS.md`):
     - команда: `make test`
     - exit code: `0`
     - результат: Ruff — `All checks passed!`; pytest — `40 passed, 1 warning in 14.34s` (та же Starlette/httpx warning); Vitest — `2 passed`, `4 passed` тестов; Biome — `Checked 12 files ... No fixes applied.`; `tsc --noEmit` и Next production build успешны. Slow/ML real-model tests не запускались (стандартный `make test` исключает их); hosted CI и браузерное UI не запускались.
- **Garage/S3 validation (без signed URLs, upload ID и секретов):**
  - Single: presigned PUT проверен реальным HTTP PUT в Garage; `HEAD` подтвердил размер и `video/mp4`; complete перевёл клип в `processing`.
  - Multipart (100 MB + 1 byte): созданы 13 частей по 8 MB, все части загружены реальными HTTP PUT по presigned URL последней частью 1 байт; complete с ETag перевёл клип в `processing`; неверные/неполные/дублирующиеся/неупорядоченные части и неверный `upload_id` отклонены Problem Details без enqueue.
  - Mismatch cleanup: отсутствующий объект, объект неверного размера и объект неверного `Content-Type` дали 409 problem+json; существовавшие несовпавшие объекты удалены (последующий `HEAD` — not found), статус остался `uploading`, очередь не изменилась.
  - Refusal cleanup: при ошибке инициализации multipart или `HEAD` возвращён 503 problem+json, строка клипа не осталась в ложном успешном состоянии; после восстановления S3 повторный complete прошёл успешно.
- **Quota, dedup, concurrency и idempotency:**
  - 10 резервирований приняты (`201`), 11-е — `429` с `Retry-After`; dedup-подсказка (`200`) квоту не расходует; записи предыдущего UTC-дня не блокируют текущий день; 5 параллельных запросов при 9 уже занятых местах дали ровно один `201` и четыре `429`.
  - Dedup вернул подсказку для собственного и публичного `ready` клипа; чужой приватный клип не раскрыл id/title/status и был неотличим от отсутствия совпадения; `force_upload` создал новое резервирование и вернул подсказку вместе с `clip`/`upload`.
  - 4 параллельных complete дали 4 одинаковых `200` со статусом `processing` и ровно одну задачу в Redis; повторный complete — идемпотентный `200` без нового enqueue. Ошибка enqueue вернула 503, откатила клип в `uploading` и позволила успешно завершить его повторно.
- **Проверенные ограничения/известные окна:**
  - Подтверждённое архитектурное окно без durable outbox: `enqueue_clip_processing` вызывается под блокировкой строки до `session.commit()`. Если процесс упадёт между успешным enqueue и commit либо commit завершится ошибкой (возвращается 503 с rollback в `uploading`), задача уже может находиться в Redis при строке клипа в `uploading`; повторный complete способен поставить дублирующую задачу. Идемпотентности на стороне worker/outbox в T1.1 нет по согласованному решению.
  - Multipart complete после успешного S3 completion, но до commit БД оставляет объект готовым при статусе `uploading`; повторный complete может восстановиться через `NoSuchUpload` + `HEAD`/проверку метаданных. Отдельного cleanup-процесса для прерванных multipart загрузок в T1.1 нет (это вне scope).
  - Значения `source_content_type`/`source_size_bytes` nullable в миграции для совместимости с существующими строками; старые строки без метаданных не проходят complete как новые резервирования.
  - Review note for future T1.3: daily quota is currently derived from `clips` rows. If a future physical-delete endpoint removes a clip on the same UTC day, that row no longer counts toward the daily limit. T1.1 has no delete endpoint; preserve the intended quota semantics when implementing deletion.
  - Расширение контракта по подтверждённым решениям: `force_upload` (optional bool) в запросе upload-url; ответ upload-url `{clip, upload, dedup_suggestion}`; `upload` содержит `kind: "single"` или `kind: "multipart"` с `upload_id`, `part_size`, `part_count`, `parts`; MIME mapping строгий: `.mp4 -> video/mp4`, `.webm -> video/webm`, `.mkv -> video/x-matroska`.
  - Новых зависимостей, UI, T1.2/T1.3/T2.x изменений, коммитов и push не было.
- **Файлы (`git status --short --untracked-files=all`):**
  ```text
   M HANDOFF_TO_OPENCODE.md   # pre-existing modification, not changed by T1.1
   M OPENCODE_REPORT.md       # this report + index
   M PROGRESS.md
   M frontend/openapi.json
   M frontend/src/api/contracts.ts
   M frontend/src/mocks/api.ts
   M frontend/src/openapi-contract.test.ts
   M py-backend/app/api/clips.py
   M py-backend/app/models.py
   M py-backend/app/problems.py
   M py-backend/tests/test_openapi_contract.py
  ?? py-backend/alembic/versions/0002_clip_upload_metadata.py
  ?? py-backend/app/schemas/clips.py
  ?? py-backend/tests/integration/test_clip_upload.py
  ```
- **Проверка старых тестов:** существующие тесты не удалялись и не ослаблялись; `test_auth.py`, `test_database_schema.py`, `test_garage_s3.py`, `test_storage_service.py`, `test_celery_config.py`, `test_toolchain.py` и frontend `toolchain.test.ts` прошли в полном прогоне. `test_openapi_contract.py` и frontend `openapi-contract.test.ts` расширены под новые операции; `SPEC.md` и `0001_initial_schema.py` не изменялись.

### T1.2, rev 1

- **status:** IMPLEMENTED
- **review:** REVIEWED
- **Review correction:** public scene details previously returned `clips.error_message` unconditionally. A regression test populated a diagnostic on a public ready clip and failed before the fix; details now return `error_message` only to the clip owner. Owner diagnostics remain available, preserving the existing status behavior. After the correction, `tests/integration/test_t12_library.py` passed (`4 passed`, 1 existing Starlette/httpx warning), and a fresh `make test` passed: Ruff, 59 pytest (1 existing Starlette/httpx warning), 5 Vitest, Biome, TypeScript, and Next production build.
- **Подтверждённые пользователем решения (complaint/admin):**
  - Жалобы доступны только авторизованным пользователям и только на публичные `ready`, не скрытые и не удаляемые `clip` или `dub_session`; жалоба на собственный публичный объект — `403`, приватный/скрытый/неготовый/несуществующий объект даёт одинаковый `404`.
  - Поля жалобы: `target_type`, `target_id`, `category` (`copyright`/`inappropriate`/`spam`/`other`), `comment` до 1000 символов (для `other` обязателен, пробельный отклоняется). Одна `open`-жалоба на заявителя и объект; повтор возвращает существующую (`200`) без нового расхода лимита; после закрытия можно подать новую. Заявитель не видит статус/историю и не отзывает жалобу. Статусы `open`/`resolved`/`rejected`; лимит 10 новых жалоб в час на пользователя; уведомлений и автоочистки нет.
  - Администратор определяется только `users.is_admin`, назначается локальной CLI (не API): `python -m app.cli set-admin <email> --grant|--revoke`; отсутствие пользователя/неверный режим — ненулевой exit. Без флага — `403`, без аутентификации — `401`.
  - Администратор может смотреть список/детали жалоб, скрывать/возвращать `clip` и `dub_session` (`is_hidden`), закрывать `open`-жалобу в `resolved`/`rejected`; причина обязательна. Удаления контента администратором нет. Скрытие отдельно от `is_public`, владелец не может его снять, действия обратимы, повторное no-op скрытие не создаёт новую audit-запись. `admin_audit_log` append-only (actor, timestamp, action, target, reason, old/new); автоочистки нет.
- **Краткое резюме реализации:**
  - Публичная библиотека `GET /api/clips`: только `is_public=true AND status='ready' AND is_hidden=false AND is_deleting=false`; фильтр `source_type`; `limit` по умолчанию 20, максимум 100, `offset >= 0`; порядок `created_at DESC, id DESC`; `total` считается по тем же видимым условиям; гостевой доступ разрешён; невалидные bounds/filter дают RFC 9457 `422`.
  - Детали сцены `GET /api/clips/{clip_id}/details`: владелец видит свой клип в любом статусе (кроме `is_deleting=true`, который даёт `404`); остальные — только публичный `ready`, не скрытый и не удаляемый клип; иначе эквивалентный `404`. В ответе только необходимые поля и `public_dubs` из `is_public=true AND status='ready' AND is_hidden=false AND is_deleting=false`. Presigned GET TTL 3600 секунд; `object_key`/signed PUT не возвращаются; ссылки генерируются только после проверки доступа; ошибка хранилища при подписи — `503`.
  - `GET /api/clips/{clip_id}` сохранён как прежний `ClipStatusResponse` с полями `id,title,status,duration_ms,error_message`; добавлены только проверки `is_hidden` для не-владельца и `is_deleting` для всех, чтобы сохранить T1.1 контракт без расширения существующей формы.
  - Публикация `PUT /api/clips/{clip_id}/publication`: только владелец, auth+CSRF, строгий `{is_public: bool}`, разрешено менять в любом статусе, чужой/отсутствующий/удаляемый клип — эквивалентный `404`; ответ `{id,is_public}`. Каталог/детали по-прежнему показывают клип другим только в `ready`.
  - Удаление дубля `DELETE /api/dub-sessions/{session_id}`: только `DubSession.user_id`, ответ `204`; `rendering` — `409`; удаляются result-видео (если есть), все `DubTake.audio_key` и строка сессии (takes каскадно); клип и остальные сессии сохраняются.
  - Удаление клипа `DELETE /api/clips/{clip_id}`: только владелец; `processing` или любая сессия в `rendering` — `409`; при наличии чужих сессий клип только снимается с публикации (`is_public=false`) с ответом `{id,outcome:"hidden"}`, все строки/объекты сохраняются; без чужих сессий удаляются все известные S3-ключи клипа/сессий/takes (список из БД, дедупликация) и строки БД, ответ `{id,outcome:"deleted"}`.
  - Двухшаговое удаление без outbox: транзакционно выставляется `is_deleting=true` (объект сразу исчезает из выдачи и не получает ссылок), затем идемпотентно удаляются S3-объекты (отсутствующие считаются удалёнными), затем БД-строки. Ошибка S3/БД возвращает RFC 9457 `503` без ложного успеха; повторный запрос продолжает очистку.
  - Квота загрузок сохранена после физического удаления: новая таблица `clip_upload_reservations`; `upload-url` резервирует слот вместе с созданием клипа, учитывает резервирования и legacy-строки `clips` без резервирования; `clip_id` при удалении становится `NULL` по FK `SET NULL`, а `user_id`/`created_at` сохраняются.
  - Жалобы: `POST /api/complaints` (`201` новая, `200` duplicate open), строгая валидация, privacy-safe receipt `{id,target_type,target_id,category,comment,created_at}`; rate limit 10 новых/час с `Retry-After`, дубли не расходуют квоту; строки жалоб не содержат FK на target_id и сохраняются после удаления объекта.
  - Административные routes: `GET /api/admin/complaints`, `GET /api/admin/complaints/{complaint_id}`, `POST /api/admin/complaints/{complaint_id}/close`, `PUT /api/admin/moderation/{target_type}/{target_id}`; строгие схемы, `403` для не-админа, `409` при повторном закрытии; скрытие/возврат меняют только `is_hidden` и пишут audit при реальном изменении.
  - Миграция `0003_library_moderation` (down_revision `0002_clip_upload_metadata`, upgrade/downgrade): `users.is_admin`; `clips.is_hidden/is_deleting`; `dub_sessions.is_hidden/is_deleting`; таблица `clip_upload_reservations` с FK/уникальностью/индексом и backfill из существующих `clips`; `complaints` с CHECK-ограничениями, индексами и частичным unique-индексом одной `open`-жалобы; `admin_audit_log` с CHECK-ограничениями и индексом. `0001` не изменялась; drift/round-trip проверены.
  - OpenAPI: `make openapi` обновил `frontend/openapi.json`; frontend `contracts.ts`, `mocks/api.ts` и `openapi-contract.test.ts` расширены новыми types/routes/responses/errors; UI не добавлялся. Admin CLI — новый `app/cli.py`, зависимости/lock-файлы не менялись.
- **Логи выполнения:**
  1. Red-этап TDD (до реализации, командный выход `1`):
     - команда: `set -e; set -a; . ./.env; set +a; sh scripts/infra.sh up; cd py-backend; uv run --locked pytest -q tests/integration/test_t12_library.py tests/integration/test_t12_deletion.py tests/integration/test_t12_complaints.py tests/integration/test_t12_admin.py tests/integration/test_database_schema.py tests/test_openapi_contract.py`
     - результат: `22 failed, 5 passed, 1 warning, 1 error in 8.91s`
     - причина: функционально отсутствовали новые schema/миграция/таблицы (`column "is_hidden" of relation "clips" does not exist`, `relation "complaints" does not exist`, `relation "clip_upload_reservations" does not exist`) и новые OpenAPI operations; один teardown error — `InFailedSqlTransaction` после падения вставки из-за отсутствующей колонки. Импортных/синтаксических ошибок не было; после реализации миграции и routes ошибки устранены.
  2. Targeted backend после реализации (до обновления snapshot, `exit 0`):
     - команда: `set -a; . ./.env; set +a; cd py-backend && uv run --locked pytest -q tests/integration/test_database_schema.py tests/test_openapi_contract.py tests/integration/test_t12_library.py tests/integration/test_t12_deletion.py tests/integration/test_t12_complaints.py tests/integration/test_t12_admin.py -k 'not committed_openapi_snapshot'`
     - результат: `26 passed, 1 deselected, 1 warning in 15.57s`; warning — `StarletteDeprecationWarning` про `httpx` в TestClient.
  3. OpenAPI:
     - команда: `make openapi`
     - результат: exit `0`; `frontend/openapi.json` перегенерирован и отформатирован Biome (`Fixed 1 file`).
  4. Targeted frontend contract:
     - команда: `cd frontend && npm test -- --run src/openapi-contract.test.ts` (с pinned Node из `scripts/ensure-node.sh`)
     - результат: exit `0`, `1 passed` test file, `4 passed` tests; `npm run lint` — Biome `Checked 12 files`, без ошибок; `npm run typecheck` — `tsc --noEmit` прошёл. (Первый запуск нового теста выявил ошибку в самом тестовом ассерте — неожиданный `resolves` без `await`; исправлено, после чего тест прошёл.)
  5. Полный прогон (перед запуском обновлён `PROGRESS.md`):
     - команда: `make test`
     - результат: exit `0`; Ruff — `All checks passed!`; pytest — `59 passed, 1 warning in 28.13s` (та же Starlette/httpx warning); Vitest — `2 passed` files, `5 passed` tests; Biome — `Checked 12 files ... No fixes applied.`; `tsc --noEmit` прошёл; Next production build успешно (`Compiled successfully`, статические страницы построены).
     - slow/ML real-model tests не запускались: стандартная команда `make test` использует `pytest -m "not slow"`; hosted CI и браузерный UI не запускались.
- **Проверенные результаты (библиотека, публикация, ссылки, удаление):**
  - Библиотека: публичные `ready` клипы видны гостю/пользователям; private/uploading/processing/failed/hidden/deleting не попадают в items и total; фильтр `source_type`, границы `limit`/`offset`, дефолт/максимум и стабильный порядок `created_at DESC, id DESC` проверены на реальной PostgreSQL; невалидные параметры дают `422 application/problem+json`.
  - Детали/видимость: владелец видит свои private/non-ready/hidden сцены; гость и другие пользователи — только public ready не скрытые; private/non-ready/hidden/deleting/unknown дают эквивалентный `404` Problem Details; внутренние `error_message` не раскрываются в публичной выдаче; в деталях только public ready dub summaries, private/non-ready/hidden/deleting dub не раскрываются.
  - Presigned GET: ссылки на видео/миниатюру и public dub result реально открывают объекты в Garage; TTL строго 3600 секунд; у unauthorized/private/non-ready ресурсов ссылок нет; в ответах и логах нет `object_key`, source upload URL или секретов.
  - Публикация: только владелец, auth и CSRF обязательны; чужой/несуществующий ID дают эквивалентный `404`; изменение `is_public` в любом статусе не показывает non-ready клип в каталоге; публикация/снятие обновляют выдачу/детали, не раскрывая private dubs; скрытый админом клип остаётся скрытым для других даже после публикации.
  - Удаление дубля: owner-only, foreign/missing неразличимы как `404`, `rendering` — `409`; удаляются result/take объекты и строки takes/session, клип/сегменты/переводы/чужие сессии и их объекты сохраняются.
  - Удаление клипа: `processing`/наличие rendering-сессии — `409`; при чужих сессиях возвращается `outcome:"hidden"` с `is_public=false`, все строки и S3-объекты всех пользователей сохраняются; без чужих сессий удаляются объекты source/video/audio/thumbnail/results/takes и строки DB с соблюдением FK; reservation остаётся с `clip_id=NULL`, слот квоты не освобождается.
  - S3 failure/retry: при частичной ошибке удаления возвращается `503`, объекты удаляются идемпотентно, строка остаётся с `is_deleting=true`; после восстановления хранилища повторный запрос удаляет оставшиеся объекты/строки и возвращает успех; отсутствующие объекты (`404`/`NoSuchKey`) считаются удалёнными; чужие объекты не затрагиваются.
  - Жалобы/админ: проверены auth/CSRF, валидация категорий/комментария/`other`, эквивалентный `404` для private/non-ready/hidden/deleting/unknown, `403` на свой публичный объект, duplicate open возвращает ту же запись `200`, отсутствие утечки reporter/status в receipt, rate limit 10/час и `Retry-After`, возможность новой жалобы после закрытия; admin CLI grant/revoke, `401/403` без прав, список/детали/пагинация/закрытие/повторное закрытие `409`, hide/unhide clip/dub, audit-записи и отсутствие дубля audit при no-op, отсутствие запрещённых полей утечки в admin-выдаче.
- **Ограничения/известные вопросы:**
  - Durable outbox не добавлялся по согласованному решению: при сбое между S3 и БД клиент получает `503` с `is_deleting=true`, повторный `DELETE` обязателен для завершения очистки; фонового cleanup-процесса для зависших `is_deleting` в рамках T1.2 нет.
  - `complaints.target_id` намеренно без FK, чтобы жалобы сохранялись после удаления объекта; автоматической очистки жалоб/audit в MVP нет.
  - `admin` назначается только локальной CLI; отдельного API/UI управления ролями нет. Complaint/audit содержат только синтетические тестовые данные; чувствительные тексты в отчёт не включались.
  - Slow/ML real-model тесты не запускались; hosted GitHub Actions и UI-браузерный сценарий не проверялись (UI вне scope).
  - Коммит и push не выполнялись.
- **Файлы (`git status --short --untracked-files=all`):**
  ```text
   M HANDOFF_TO_OPENCODE.md   # pre-existing modification, not changed by T1.2
   M OPENCODE_REPORT.md       # this report + index
   M PROGRESS.md
   M SPEC.md                  # confirmed F5/complaint/admin decisions, edited with explicit permission
   M frontend/openapi.json
   M frontend/src/api/contracts.ts
   M frontend/src/mocks/api.ts
   M frontend/src/openapi-contract.test.ts
   M py-backend/app/api/auth.py
   M py-backend/app/api/clips.py
   M py-backend/app/main.py
   M py-backend/app/models.py
   M py-backend/app/schemas/clips.py
   M py-backend/tests/integration/test_database_schema.py
   M py-backend/tests/test_openapi_contract.py
  ?? py-backend/alembic/versions/0003_library_moderation.py
  ?? py-backend/app/api/admin.py
  ?? py-backend/app/api/complaints.py
  ?? py-backend/app/api/dub_sessions.py
  ?? py-backend/app/cli.py
  ?? py-backend/app/schemas/complaints.py
  ?? py-backend/app/services/deletion.py
  ?? py-backend/tests/integration/t12_helpers.py
  ?? py-backend/tests/integration/test_t12_admin.py
  ?? py-backend/tests/integration/test_t12_complaints.py
  ?? py-backend/tests/integration/test_t12_deletion.py
  ?? py-backend/tests/integration/test_t12_library.py
  ```
- **Проверка старых тестов:** существующие `test_auth.py` (7), `test_clip_upload.py` (13), `test_database_schema.py` (7), `test_garage_s3.py` (3), `test_storage_service.py` (5), `test_celery_config.py`, `test_toolchain.py`, frontend `toolchain.test.ts` и прежние OpenAPI/frontend contract проверки прошли в полном `make test`; тесты T1.1 не ослаблялись и не удалялись, `GET /api/clips/{clip_id}` сохранил прежние поля/видимость. `001_initial_schema.py` не изменялась; `SPEC.md` обновлён только по подтверждённым пользователем решениям с его разрешения.

### H-01, rev 1

- **status:** ACCEPTED
- **review:** ACCEPTED
- **Логи выполнения:**
  1. Проверка старого поведения CI (placeholder из `.env.example`):
     - команда: `GARAGE_RPC_SECRET=replace-with-a-random-local-value python3 scripts/render_garage_config.py`
     - exit code: `1`
     - ключевой вывод: `GARAGE_RPC_SECRET must be 64 lowercase hexadecimal characters`
  2. Остановка основного окружения перед снимком (без удаления volumes):
     - команда: `make infra-down`
     - exit code: `0`
  3. Подготовка индекса:
     - команда: `git add -A`
     - exit code: `0`
  4. Создание чистого снимка из индекса:
     - команда: `test ! -e /tmp/dubflow-clean-checkout-h01-r1 && mkdir -p /tmp/dubflow-clean-checkout-h01-r1 && git checkout-index -a --prefix=/tmp/dubflow-clean-checkout-h01-r1/`
     - exit code: `0`
  5. Первый запуск тестов в снимке:
     - команда: `make test` (workdir: `/tmp/dubflow-clean-checkout-h01-r1`)
     - exit code: `2` (make сообщил `Error 1` от `scripts/infra.sh`)
     - ключевой вывод: `Error response from daemon: rootlessport listen tcp 0.0.0.0:3900: bind: address already in use`
     - причина: оставшийся от предыдущего прогона контейнер `dubflow-clean-checkout-verified` (не основной checkout) занимал порт 3900. Остановлен без удаления volumes:
       - команда: `podman stop dubflow-clean-checkout-verified-garage-1 dubflow-clean-checkout-verified-postgres-1 dubflow-clean-checkout-verified-redis-1`
       - exit code: `0`
  6. Повторный запуск тестов в чистом снимке:
     - команда: `make test` (workdir: `/tmp/dubflow-clean-checkout-h01-r1`)
     - exit code: `0`
     - ключевой вывод: `All checks passed!`; `4 passed in 2.70s` (pytest); `Test Files 1 passed (1)`, `Tests 1 passed (1)` (Vitest); Biome — `No fixes applied.`; `tsc --noEmit` прошёл; Next production build прошёл.
  7. Проверка автоматически созданного `.env` в снимке:
     - команда: `stat -c '%a %n' .env`
     - exit code: `0`
     - вывод: `600 .env`
  8. Остановка окружения снимка (без удаления volumes):
     - команда: `make infra-down` (workdir: `/tmp/dubflow-clean-checkout-h01-r1`)
     - exit code: `0`
- **Чем завершилось:** старый сценарий копирования `.env.example` подтверждённо падал на валидации `GARAGE_RPC_SECRET`; CI переведён на `python3 scripts/bootstrap_env.py`; README и PROGRESS описывают единый сценарий автоматической генерации `.env`; `.gitignore` игнорирует `*.swp` и `*.kate-swp`; clean-snapshot `make test` прошёл. Коммит не создавался, push не выполнялся.
- **Файлы (затронутые H-01, `git status --short`):**
  ```text
  A  .github/workflows/ci.yml
  M  .gitignore
  A  OPENCODE_REPORT.md
  A  PROGRESS.md
  A  README.md
  ```
- **Проверка старых тестов:** существующие тесты не изменялись и не удалялись: `py-backend/tests/test_toolchain.py`, `py-backend/tests/integration/test_garage_s3.py`, `frontend/src/toolchain.test.ts` остались без изменений H-01.

### H-02, rev 1

- **status:** ACCEPTED
- **review:** ACCEPTED
- **Логи выполнения:**
  1. Сортировка импортов (workdir `py-backend`):
     - команда: `uv run --locked ruff check --select I --fix app/models.py alembic/env.py alembic/versions/0001_initial_schema.py tests/integration/test_database_schema.py`
     - exit code: `0`
     - вывод: `Found 3 errors (3 fixed, 0 remaining).`
  2. Форматирование:
     - команда: `uv run --locked ruff format app/models.py alembic/env.py alembic/versions/0001_initial_schema.py tests/integration/test_database_schema.py`
     - exit code: `0`
     - вывод: `4 files reformatted`
  3. Первичная проверка:
     - команда: `uv run --locked ruff check app/models.py alembic/env.py alembic/versions/0001_initial_schema.py tests/integration/test_database_schema.py`
     - exit code: `1`
     - вывод: `E501 Line too long (102 > 100)` в `tests/integration/test_database_schema.py:183:101` (строка SQL `INSERT INTO clips ...`).
  4. Устранение E501: строковый литерал SQL разбит на две соседние строки без изменения содержимого запроса и логики/ассертов (правка через edit tool, не изменение поведения).
  5. Финальная проверка:
     - команда: `uv run --locked ruff check app/models.py alembic/env.py alembic/versions/0001_initial_schema.py tests/integration/test_database_schema.py`
     - exit code: `0`
     - вывод: `All checks passed!`
- **Чем завершилось:** импорт-сортировка и форматирование применены, E501 устранён, целевой Ruff проходит. Логика миграции и ограничений не менялась.
- **Файлы (`git status --short --untracked-files=all`):**
  ```text
  ?? py-backend/alembic/env.py
  ?? py-backend/alembic/versions/0001_initial_schema.py
  ?? py-backend/app/models.py
  ?? py-backend/tests/integration/test_database_schema.py
  ```
- **Проверка старых тестов:** `py-backend/tests/test_toolchain.py`, `py-backend/tests/integration/test_garage_s3.py`, `frontend/src/toolchain.test.ts` не менялись. Новый тест T0.1 `py-backend/tests/integration/test_database_schema.py` затронут только форматированием/переносом строки в рамках явной задачи H-02; ассерты и логика не менялись.

### H-03, rev 1

- **status:** ACCEPTED
- **review:** ACCEPTED
- **Логи выполнения:**
  1. Полный прогон из корня:
     - команда: `make test`
     - exit code: `0`
     - ключевой вывод: `All checks passed!` (Ruff); `collected 8 items`; `tests/integration/test_database_schema.py ....`, `tests/integration/test_garage_s3.py ...`, `tests/test_toolchain.py .`; `8 passed in 6.19s`; Vitest `Test Files 1 passed (1)`, `Tests 1 passed (1)`; Biome `Checked 8 files ... No fixes applied.`; `tsc --noEmit` прошёл; Next production build прошёл.
  2. Slow/ML-тесты не запускались: стандартная команда `make test` использует pytest с `-m "not slow"`.
- **Чем завершилось:** полный `make test` прошёл, включая новый integration suite T0.1 (`test_database_schema.py`, 4 passed) и существующие S3/toolchain тесты (4 passed суммарно). Коммит не создавался.
- **Файлы:** кодовые файлы командой H-03 не изменялись; после выполнения обновлены отчётные файлы:
  ```text
   M OPENCODE_REPORT.md
   M PROGRESS.md
  ```
- **Проверка старых тестов:** существующие тесты не изменялись и не удалялись; все 8 pytest-тестов и frontend toolchain test прошли.

### H-04, rev 1

- **status:** ACCEPTED
- **review:** ACCEPTED
- **Логи выполнения:**
  1. Сортировка импортов (workdir `py-backend`):
     - команда: `uv run --locked ruff check --select I --fix app/celery_app.py app/main.py tests/test_celery_config.py tests/integration/test_storage_service.py`
     - exit code: `0`
     - вывод: `Found 1 error (1 fixed, 0 remaining).`
  2. Форматирование:
     - команда: `uv run --locked ruff format app/celery_app.py app/main.py tests/test_celery_config.py tests/integration/test_storage_service.py`
     - exit code: `0`
     - вывод: `2 files reformatted, 2 files left unchanged`
  3. Финальная проверка:
     - команда: `uv run --locked ruff check app/celery_app.py app/main.py tests/test_celery_config.py tests/integration/test_storage_service.py`
     - exit code: `0`
     - вывод: `All checks passed!`
- **Чем завершилось:** импорт-сортировка и форматирование применены, целевой Ruff проходит; поведение не менялось, логика не редактировалась.
- **Файлы (`git status --short --untracked-files=all`):**
  ```text
  ?? py-backend/app/celery_app.py
  ?? py-backend/app/main.py
  ?? py-backend/tests/integration/test_storage_service.py
  ?? py-backend/tests/test_celery_config.py
  ```
- **Проверка старых тестов:** существующие тесты не изменялись и не удалялись; файлы T0.2 обработаны только Ruff import sorting/formatting.

### H-05, rev 1

- **status:** ACCEPTED
- **review:** ACCEPTED
- **Логи выполнения:**
  1. Полный прогон из корня:
     - команда: `make test`
     - exit code: `0`
     - ключевой вывод: `All checks passed!` (Ruff); `collected 16 items`; `tests/integration/test_database_schema.py ....`, `tests/integration/test_garage_s3.py ...`, `tests/integration/test_storage_service.py .....`, `tests/test_celery_config.py ...`, `tests/test_toolchain.py .`; `16 passed, 1 warning in 7.61s`; Vitest `Test Files 1 passed (1)`, `Tests 1 passed (1)`; Biome `Checked 8 files ... No fixes applied.`; `tsc --noEmit` прошёл; Next production build прошёл.
  2. Предупреждение: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead` в `tests/integration/test_storage_service.py::test_fastapi_health_route`; тесты не блокирует.
  3. Slow/ML-тесты не запускались (`make test` использует `pytest -m "not slow"`).
- **Чем завершилось:** полный `make test` прошёл, включая все 16 backend-тестов на PostgreSQL/Redis/Garage и frontend проверки. Коммит не создавался.
- **Файлы:** кодовые файлы командой H-05 не изменялись; после выполнения обновлены отчётные файлы:
  ```text
   M OPENCODE_REPORT.md
   M PROGRESS.md
  ```
- **Проверка старых тестов:** существующие тесты не изменялись и не удалялись; все 16 pytest-тестов и frontend toolchain test прошли.

## ACCEPTED_ARCHIVE

H-02 rev 1, H-03 rev 1, H-04 rev 1 и H-05 rev 1 приняты; детальные логи выше оставлены как архивная запись.
