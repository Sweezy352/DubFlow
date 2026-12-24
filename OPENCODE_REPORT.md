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
