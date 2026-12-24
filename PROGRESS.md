# DubFlow — ход разработки

## 1. Текущая задача и статус
- Проверка T1.2 по `OPENCODE_REPORT.md` завершена с review-fix: закрыта утечка `error_message` публичного ready-клипа в scene details; regression test подтвердил падение до исправления. После исправления library suite — `4 passed` (1 известное Starlette/httpx warning), полный `make test` — Ruff passed, pytest `59 passed` (1 то же warning), Vitest `5 passed`, Biome, TypeScript и Next production build прошли. T1.3/T2.x/T3.x не начаты; коммита нет.
- Подтверждено пользователем: жалобы только авторизованные на публичные `ready` clip/dub_session, не на свои; категории `copyright`/`inappropriate`/`spam`/`other`, комментарий до 1000 символов (обязателен для `other`); приватный/несуществующий объект — одинаковый `404`.
- Жалобы: одна `open` на заявителя+объект (повтор возвращает существующую), после закрытия можно новую; статусы `open`/`resolved`/`rejected`; заявитель не видит статус/историю и не отзывает; лимит 10 новых жалоб в час; уведомлений нет; жалобы не чистятся автоматически.
- Админ: `users.is_admin` новой миграцией, назначается локальной CLI-командой (не API); доступны список/детали жалоб, скрыть/вернуть clip/dub, закрыть жалобу; удаления контента админом нет. Скрытие — отдельные `is_hidden`, не `is_public`; владелец не снимает; скрытое не видно другим и не получает новых ссылок; действия обратимы; append-only `admin_audit_log` (кто, когда, действие, объект, причина, old/new).
- F5: `is_public` можно менять в любом статусе (каталог только `ready`); presigned GET TTL 1ч для видео/миниатюры сцены и public ready dub result, без `object_key`; удаление при `processing`/`rendering` — `409`; клип с чужими дубами только снимается с публикации; удаление — транзакционная пометка `is_deleting`, затем идемпотентное удаление S3, затем БД, при ошибке `503` и retry; удаление не освобождает суточную квоту — новая таблица `clip_upload_reservations` с миграцией и backfill.
- `SPEC.md` обновлён под подтверждённые решения (permission пользователя); показан diff. Red-тесты T1.2 написаны: `test_t12_library.py`, `test_t12_deletion.py`, `test_t12_complaints.py`, `test_t12_admin.py`, расширены schema/OpenAPI contract tests. Red-этап подтверждён: команда pytest завершилась `22 failed, 5 passed, 1 warning, 1 error` — отсутствовали новые колонки/таблицы/миграция (`clips.is_hidden`, `complaints`, `clip_upload_reservations`) и OpenAPI operations; teardown error был следствием aborted transaction из-за отсутствующей колонки. Для сохранения точного T1.1 контракта `GET /api/clips/{clip_id}` (status-only) детали вынесены в отдельный `GET /api/clips/{clip_id}/details`; T1.2 integration-тесты обновлены под этот путь. Реализованы migration 0003, library/details/publication/deletion/complaints/admin routes и admin CLI. Targeted backend зелёный прогон: `26 passed, 1 deselected, 1 warning`; Ruff замечания исправлены. `make openapi` обновил snapshot; frontend contracts/mocks/contract tests расширены новыми routes, targeted Vitest `src/openapi-contract.test.ts` — `4 passed`, Biome/TypeScript без ошибок. Полный `make test` — exit 0: Ruff `All checks passed!`; pytest `59 passed, 1 warning` (Starlette/httpx); Vitest `2 files / 5 tests passed`; Biome 12 files без замечаний; `tsc --noEmit` и Next production build прошли. Slow/ML real-model тесты не запускались; коммит не создан. Затем review обнаружил и исправил утечку `error_message` в публичных scene details; post-fix regression и полный `make test` прошли.
- Review T1.1 выявил и исправил существенное расхождение со SPEC: непроверенный клиентский SHA-256 больше не записывается в `clips.sha256`, зарезервированное для доверенного хэша воркера. Новые ожидания тестов сначала дали 2 ожидаемых падения, после исправления оба regression tests прошли. Подсказка продолжает использоваться только для немедленного visibility-aware dedup.
- Добавлены integration tests `tests/integration/test_clip_upload.py` для upload-url, multipart, complete, quota, dedup visibility, GET visibility и отказов S3/очереди. Красный этап TDD подтверждён: до реализации новые routes дали функциональный `405 Method Not Allowed`; после реализации targeted suite и schema tests прошли — `17 passed`.
- Реализованы миграция 0002, строгие схемы, upload-url/complete, S3 HEAD/multipart cleanup, атомарная UTC-квота и идемпотентная очередь; OpenAPI snapshot, frontend types/mocks/tests обновлены, targeted Vitest — `3 passed`.
- Review fix: клиентский SHA-256 используется только для немедленного dedup-поиска и не сохраняется в `clips.sha256`; регрессионные ожидания проверяют, что поле остаётся `NULL` до доверенного вычисления воркером. До исправления оба регрессионных теста падали, после — прошли.
- Полный `make test` прошёл: Ruff — All checks passed; pytest — `40 passed` (1 известное Starlette/httpx warning); Vitest — `4 passed`; Biome, TypeScript и Next production build прошли. Slow/ML real-model тесты не запускались. Коммит не создавался.
- `OPENCODE_REPORT.md` проверен: H-01–H-05 ACCEPTED.
- При подготовке handoff до начала реализации T1.1 рабочее дерево было чистым; handoff и progress были первыми изменёнными файлами этого этапа.
- Пользователь подтвердил login rate limit: 5 неудачных попыток за 15 минут на IP и email.
- Добавлены integration tests для регистрации, Argon2id-хэша, cookie/JWT/CSRF, `/me`, ошибок RFC 9457, конфликтов регистрации и ограничения входа.
- Красный этап TDD: targeted pytest завершился ожидаемо `5 failed`; все запросы auth получили `404 Not Found`, поскольку auth routes отсутствуют. PostgreSQL миграция и Garage/Redis/PostgreSQL test setup прошли.
- Добавлен тест доступа к приватному клипу: владелец видит статус, чужому пользователю приватный и отсутствующий ID должны возвращать одинаковый `404`.
- Добавлены модули DB dependency, RFC 9457, JWT/CSRF, Argon2id auth routes, login limits в Redis, cookie-based CORS и приватная выдача статуса клипа; полный зелёный прогон подтверждён ниже.
- Ruff check новых файлов прошёл. `ruff format --check` сообщил, что один файл (`app/security.py`) требует форматирования; pytest этим запуском не был вызван. Bootstrap добавил недостающие AUTH настройки только в локальный ignored `.env`.
- После форматирования auth integration suite: 3 passed, 3 failed. Причина — три теста повторно использовали email/username в одном модульном наборе; тестовые префиксы разнесены, production behavior не менялся.
- Целевой auth integration suite после изоляции тестовых аккаунтов прошёл: 6 passed; Ruff check и format check новых файлов прошли. Сохранилось предупреждение Starlette/httpx из предыдущего прогона.
- После добавления негативных проверок выявилась изоляция тестов rate-limit: Redis правильно сохранял общий IP-счётчик между тестовыми случаями, поэтому повторный suite получил 429 до ожидаемого входа. Production rate-limit не менялся; каждому тестовому клиенту назначен отдельный loopback IP.
- Целевой auth suite после изоляции IP прошёл: 7 passed; Ruff check прошёл. Известное предупреждение Starlette TestClient/httpx сохраняется.
- При review перед полным прогоном обнаружены ещё два edge case для исправления: CORS middleware должен оборачивать CSRF middleware, чтобы browser видел RFC error; `Retry-After` должен учитывать только исчерпанные IP/email лимиты. В `.env.example` JWT secret теперь пустой, а локальный bootstrap генерирует настоящее значение в ignored `.env`.
- Исправлен порядок CORS/CSRF middleware; rate limit теперь возвращает TTL только исчерпанного IP/email bucket. Прямые зависимости приведены к точным lock-версиям (pwdlib 0.4.2, PyJWT 2.15.1, Redis 8.2.1). Добавлены тесты RFC validation response, CSRF forgery с CORS response и сброса rate limit после успешного входа; ещё не запускались.
- `uv lock --check` ожидаемо сообщил о несоответствии requirements после перехода с диапазонов на точные версии; синхронизация `uv.lock` ещё не запускалась.
- `uv lock` синхронизировал exact pins, `uv lock --check` и Ruff прошли. Auth suite: 6 passed, 1 failed, потому что повторные `POST /login` после установления auth cookie не передавали CSRF header; test теперь использует выданный CSRF cookie token.
- Финальный targeted auth suite: 7 passed; Ruff/format/lock проверки прошли. Есть прежнее предупреждение `StarletteDeprecationWarning` про `httpx`.
- Полный `make test` после T0.3 завершился с кодом 0: Ruff, pytest 23 passed (1 известное предупреждение Starlette/httpx), Vitest 1 passed, Biome, TypeScript и Next production build прошли.
- После этого уточнён bootstrap: если в уже существующем `.env` AUTH_JWT_SECRET пустой, скрипт создаёт и добавляет локальное случайное значение; повторный полный `make test` прошёл.
- Общее правило Celery: soft 300s/hard 330s с env overrides; каждая ML-задача в T2.x обязана задать собственные soft/hard limits.
- Для Redis `acks_late` задан visibility timeout 360s по умолчанию и проверка, что он строго больше hard task limit; при увеличении hard limit visibility нужно увеличить.
- В целевом тесте есть предупреждение Starlette TestClient о переходе от `httpx` к `httpx2`; оно не блокирует тесты.
- Worker discovery TDD: новый тест упал по ожидаемой причине — `celery_app.conf.include` было пустым. Добавлен явный include `app.workers.tasks`; unit tests после исправления — 3 passed.
- Worker discovery regression test после фикса прошёл; финальный T0.2 targeted suite — 8 passed.
- Тест Redis visibility сначала упал с `KeyError: 'visibility_timeout'`; после настройки broker transport и validation Celery config suite прошёл: 3 passed. Затем полный `make test` прошёл: Ruff, pytest 16 passed (1 известное предупреждение Starlette), Vitest 1 passed, Biome, TypeScript и Next production build.
- До начала T0.1 `git status` был чистым. TDD-красный этап зафиксировал отсутствие Alembic `script_location`; схема и миграция реализованы, последний целевой PostgreSQL suite прошёл (4 passed).
- H-01 из `OPENCODE_REPORT.md` проверен: перечисленные изменения ограничены CI/README/PROGRESS/.gitignore, тесты не менялись; clean-snapshot `make test` успешно завершился. Отметил задачу принятой.
- H-01 (закрытие проблем T0.0): CI больше не копирует `.env.example` в `.env`, а вызывает `python3 scripts/bootstrap_env.py`; README и `PROGRESS.md` описывают единый сценарий автоматической генерации `.env`; в `.gitignore` добавлены `*.swp` и `*.kate-swp`; отчёт записан в `OPENCODE_REPORT.md`.
- Подтверждено падение старого placeholder-сценария: `GARAGE_RPC_SECRET=replace-with-a-random-local-value python3 scripts/render_garage_config.py` завершился с кодом 1 и сообщением `GARAGE_RPC_SECRET must be 64 lowercase hexadecimal characters`.
- Основное окружение остановлено через `make infra-down` (exit 0) без удаления volumes. Оставшийся старый snapshot-контейнер `dubflow-clean-checkout-verified` занимал порт 3900; он остановлен через `podman stop` без удаления volumes.
- Новый snapshot `/tmp/dubflow-clean-checkout-h01-r1` создан из staged index через `git checkout-index -a --prefix=.../`. Первый `make test` упал с exit 2 из-за занятого порта 3900; после остановки старого окружения повторный `make test` прошёл: Ruff — All checks passed, pytest — 4 passed, Vitest — 1 passed, Biome, TypeScript и Next production build прошли. `.env` создан автоматически с mode 600. Окружение snapshot остановлено через `make infra-down` (exit 0) без удаления volumes.
- Исторические проверки T0.0: генерация случайного ignored `.env`, автоматический запуск Podman user socket и скачивание pinned Node 26 с проверкой SHA-256.
- Полный `make test` прошёл из fresh snapshot `/tmp/dubflow-clean-checkout-verified`, созданного из staged index: без `.env`, `.local`, зависимостей и заранее активного Podman socket. Инфраструктура поднялась автоматически; Ruff, pytest 4 passed, Vitest 1 passed, Biome, TypeScript и Next production build прошли.
- Node bootstrap проверен: из Node 22 он загрузил официальный Node 26.15.1 и SHA-256 совпал.
- Индекс подготовлен и проверен: в staged файлах только T0.0 изменения; `.env`, Garage config, node_modules, `.venv` и кэши игнорируются.
- Bootstrap исправлен по результатам чистых запусков: stale Podman socket определяется по systemd unit; pinned Node path абсолютный; checksum output не загрязняет command substitution. Новый чистый прогон прошёл целиком.
- `ffprobe` из FFmpeg 9.1 подтвердил длительность fixture `2.435011` секунды (2,435 мс в annotation); финальный полный прогон прошёл.
- Backend lock успешно генерируется для Linux, Windows и Apple Silicon macOS; Playwright 1.66.1 и headless Chromium 161.0.8219.4 установлены на машине разработчика.
- Реальный браузер: разрешённый `localhost:3000` может PUT/GET и читает ETag; `127.0.0.1:3000` как чужой Origin не может прочитать GET и его PUT отклоняется браузером.
- В чистом `python:3.14.11-slim` Linux-контейнере `uv sync --locked --extra ml` установил 161 пакет; без загрузки моделей успешно импортированы demucs, faster_whisper, pyannote.audio, scenedetect, silero_vad, torch, torchaudio и torchcodec. Torch/TorchAudio импортируются как 2.11.0+cu130.
- Финальный `make test` после encoder FFmpeg 9.1 прошёл: Ruff; pytest 4 passed; Vitest 1 passed; Biome, TypeScript и Next production build прошли.
- Коммит не создавался.

## 2. Следующий шаг
- Ожидать дальнейших указаний пользователя; не коммитить и не начинать T1.3/T2.x/T3.x.

## 3. Выполненные задачи и подзадачи PLAN.md
- T0.0: каркас инфраструктуры, lock-файлы, CI, короткие собственные тестовые медиа, браузерный CORS и S3 smoke-тесты завершены.
- T0.0: Garage 2.6.0, PostgreSQL 19.0 и Redis 8.10.0 поднимались rootless Podman Compose.
- T0.0: presigned PUT/GET, multipart upload (часть 5 MiB плюс последняя часть), Range, разрешённый CORS origin и доступность ETag проверены; неизвестный Origin тогда получил 403, но с `Access-Control-Allow-Origin: *`.
- Вне PLAN-задач: H-01 — исправление CI, синхронизация документации по `.env`, игнорирование swap-файлов и повторный clean-snapshot прогон `make test`; подтверждённые решения ранее добавлены в `SPEC.md`; этот прогресс не означает завершения T0.0.
- T0.1: DDL migration, SQLAlchemy models, Alembic environment и lock обновлены; целевой suite покрывает upgrade/downgrade/re-upgrade, not-null/defaults, enum/time/range checks, unique/FK, принадлежность сегмента клипу сессии и правила удаления.
- Полный workflow T0.1 после H-02/H-03 прошёл. В T0.2 тест-first красный прогон выявил отсутствие сервисов; после реализации целевой suite прошёл 7 тестов. Полный `make test` T0.2 после H-04/H-05 прошёл: 16 passed.
- T0.3: регистрация/вход, Argon2id, JWT HttpOnly cookie, CSRF, RFC 9457, rate limit на Redis, `/me` и выдача статуса клипа только владельцу либо для публичного готового клипа; 7 auth integration tests и полный `make test` прошли.
- T0.4: OpenAPI contracts for current endpoints, pinned JSON snapshot at `frontend/openapi.json`, snapshot drift tests, and executable frontend mock API.
- T1.1: реализованы direct upload reservation, single/multipart completion, authorized status, UTC-quota, dedup visibility, migration 0002, OpenAPI/frontend mock contract; review найденной ошибки доверия к SHA-256 исправлен, review завершён. Post-fix `make test`: pytest 40 passed и frontend 4 passed.
- T1.2: реализованы F5 public library/details/publication, owner deletion dub/clip с двухшаговым `is_deleting` и идемпотентным S3 cleanup, `clip_upload_reservations` для сохранения суточной квоты, complaints/admin moderation/audit, `users.is_admin` + локальная CLI, migration 0003, OpenAPI snapshot, frontend contracts/mocks/contract tests. Red: 22 failed, 5 passed, 1 warning, 1 error; targeted backend 26 passed (1 deselected), targeted frontend 4 passed; полный `make test`: exit 0, Ruff passed, pytest 59 passed (1 Starlette warning), Vitest 5 passed, Biome/TypeScript/Next build прошли. Slow/ML не запускались; коммит не создан.
- Красный этап TDD подтверждён: новый модуль собрал 4 теста, все 4 остановились в setup на `alembic.util.exc.CommandError: No 'script_location' key found in configuration.` Это ожидаемая причина — в backend пока отсутствуют `alembic.ini`/migration environment.
- После красного прогона добавлены согласованные описания схемы в SPEC, SQLAlchemy-модели, Alembic-конфигурация/environment и первая обратимая миграция. SQLAlchemy закреплён прямой зависимостью, `uv.lock` обновлён; зелёный тест не запускался.
- Целевой зелёный прогон на PostgreSQL: новый модуль — 4 passed, включая upgrade/downgrade/re-upgrade, DB checks/unique/FK/ON DELETE и отсутствие drift между миграцией и SQLAlchemy metadata.
- Добавлена проверка Alembic autogenerate metadata drift и выровнены имена PK/FK и DESC-индексы моделей с миграцией; после этой правки целевой тест нужно повторить.
- Повторный целевой запуск после `pythonpath=["."]` прошёл: T0.1 module — 4 passed; migration round-trip и metadata comparison успешны. Расширил проверки на user RESTRICT и каскадное удаление переводов; общий прогон пока ожидает.
- Последний полный `make test` T0.2 после H-04/H-05 прошёл: Ruff, pytest 16 passed, frontend checks/build успешны.

## 4. Созданные и изменённые файлы с назначением
- `SKILL.md` — переименованный канонический файл инструкций; добавлены требования к ведению этого файла.
- `SPEC.md` — переименованный канонический файл спецификации; внесены подтверждённые решения и уточнён критерий CORS.
- `PLAN.md` — переименованный канонический файл плана.
- `PROGRESS.md` — текущий проверяемый статус и следующий шаг.
- `.env.example`, `.gitignore`, `.python-version`, `.nvmrc`, `Makefile`, `README.md`, `docker-compose.yml` — конфигурация локальной разработки и документы запуска.
- `scripts/infra.sh`, `scripts/render_garage_config.py`, `scripts/test.sh` — генерация локальной конфигурации Garage, управление сервисами, общий прогон.
- `.github/workflows/ci.yml` — CI с генерацией `.env` через `scripts/bootstrap_env.py`.
- `OPENCODE_REPORT.md` — протокол выполнения H-01–H-05 и review T1.1.
- `py-backend/pyproject.toml`, `py-backend/uv.lock` — backend-зависимости, extra ML и lock.
- `py-backend/app/models.py` — SQLAlchemy metadata таблиц, ограничений и индексов.
- `py-backend/alembic.ini`, `py-backend/alembic/env.py`, `py-backend/alembic/versions/0001_initial_schema.py` — Alembic конфигурация и обратимая начальная схема.
- `py-backend/tests/integration/test_database_schema.py` — миграционный цикл, metadata drift, ограничения, составные FK и политика удаления.
- `py-backend/app/services/s3.py` — presigned PUT/GET, HEAD, Multipart, CORS ETag и удаление объектов.
- `py-backend/app/celery_app.py`, `app/workers/tasks.py` — Redis broker/backend, retry до 3 раз с backoff, timeout defaults и queue helper.
- `py-backend/app/main.py` — FastAPI skeleton, S3 CORS startup и health route.
- `py-backend/tests/test_celery_config.py`, `py-backend/tests/integration/test_storage_service.py` — timeout/retry settings, Garage operations, CORS, HEAD, API health и Redis enqueue.
- `py-backend/app/db.py`, `app/security.py`, `app/problems.py`, `app/schemas/auth.py`, `app/api/auth.py`, `app/api/clips.py` — SQLAlchemy sessions, JWT/Argon2id auth, signed double-submit CSRF, RFC 9457, owner/public clip visibility.
- `py-backend/app/api/clips.py`, `py-backend/tests/integration/test_clip_upload.py` — T1.1 upload endpoints and integration tests; review regression verifies a client SHA hint is not stored as the trusted clip hash.
- T0.4 changes: `py-backend/app/problems.py`, `app/api/auth.py`, `app/api/clips.py`, `app/main.py`, `app/schemas/auth.py` describe ProblemDetails/errors, auth security/headers and health schema.
- `py-backend/scripts/export_openapi.py`, `py-backend/tests/test_openapi_contract.py`, `frontend/openapi.json`, `frontend/src/api/contracts.ts`, `frontend/src/mocks/api.ts`, `frontend/src/openapi-contract.test.ts` — snapshot export/drift verification, frontend types, mock API and contract tests.
- `Makefile`, `README.md` — `make openapi` export target and snapshot update instructions.
- `py-backend/tests/integration/test_auth.py` — T0.3 registration/login/CSRF/rate-limit/problem-details/private access integration tests.
- `py-backend/pyproject.toml`, `py-backend/uv.lock` — зафиксированы pwdlib/Argon2, PyJWT и redis-py.
- `.env.example`, `scripts/bootstrap_env.py` — пустой reference для JWT secret; случайный секрет генерируется только в локальный `.env`, secure-cookie config выставлен для локального HTTP.
- `.env.example`, `scripts/bootstrap_env.py`, `Makefile`, `README.md` — timeout defaults и API/worker launch commands.
- `HANDOFF_TO_OPENCODE.md` — подробные границы, ожидаемый API/DoD, правила безопасности/удаления, TDD, stop conditions и формат отчёта OpenCode для T1.2; complaint/admin policy оставлена обязательным вопросом пользователю.
- `OPENCODE_REPORT.md` — H-01 принят после проверки.
- `py-backend/tests/test_toolchain.py`, `py-backend/tests/integration/test_garage_s3.py` — версия Python и S3 smoke-тесты.
- `py-backend/tests/fixtures/synthetic-speech.wav`, `synthetic-speech.mp4`, `speech-annotation.json` — короткий синтетический голос, тест-видео и разметка.
- `frontend/package.json`, `package-lock.json`, `.npmrc`, `.gitignore`, `biome.json`, `next-env.d.ts`, `tsconfig.json`, `vitest.config.ts`, `src/app/layout.tsx`, `src/app/page.tsx`, `src/toolchain.test.ts` — минимальная frontend-заготовка, тесты и lock.
- T1.2: `py-backend/alembic/versions/0003_library_moderation.py`, `app/api/{clips,dub_sessions,complaints,admin}.py`, `app/schemas/{clips,complaints}.py`, `app/services/deletion.py`, `app/cli.py`, `app/models.py`, `app/api/auth.py`, `app/main.py`; integration tests `tests/integration/{t12_helpers,test_t12_library,test_t12_deletion,test_t12_complaints,test_t12_admin,test_database_schema}.py` и `tests/test_openapi_contract.py`; frontend `openapi.json`, `src/api/contracts.ts`, `src/mocks/api.ts`, `src/openapi-contract.test.ts`.

## 5. Решения и подтверждённые значения
- Подтверждено пользователем: 24 ч для uploading-cleanup; GET URL 1 ч; PUT URL 15 мин; форматы mp4/webm/mkv; лимит 1 GiB/20 минут; квота 10 загрузок/сутки/пользователь; дорожки ±50 ms; пауза >2 s; pyannote.audio; stretch 0.85–1.15×; -16 LUFS и true peak ≤ -1 dBTP.
- Подтверждено пользователем: JWT в HttpOnly cookie, SameSite=Lax, срок 24 ч и CSRF-защита; RFC 9457 problem+json; пагинация 20/100, новые первыми; source languages ja/en/ru/ko/zh, target ru/en; клипы с чужими дублями только скрывать; CORS origins из env, локально http://localhost:3000.
- S3 для разработки — Garage; proxy запрещён.
- Технологический выбор по официальной документации и совместимости: Python 3.14.11, uv 0.14.0, Node.js 26.15.1 LTS, PostgreSQL 19.0, Redis 8.10.0, Garage 2.6.0; frontend Next 16.5.3, React 19.3.1, Vitest 5.1.2, Vite 8.4.5, TypeScript 6.0.3, Biome 2.6.12; backend FastAPI 0.168.4, Celery 5.7.0, Alembic 1.20.1, boto3 1.45.7, psycopg 3.3.10, pytest 9.2.0, Ruff 0.17.8.
- ML lock: Demucs 4.1.0, Silero VAD 6.3, pyannote.audio 4.2.0, PySceneDetect 0.7.4, faster-whisper 1.2.1, Torch/TorchAudio 2.11.0, TorchCodec 0.17.0. Все extras установлены и импортированы в чистом Linux/Python 3.14.11 контейнере; модели не загружались.
- Intel macOS исключён из `uv`-матрицы: ограничение Demucs там требует Torch <2.3, а pyannote.audio — Torch >=2.8.
- T0.1 подтверждено: UUID с `gen_random_uuid()`; UTC `timestamptz`; nullability/defaults; FK-delete policies; enum/language/time checks; каталожные индексы; `dub_takes.clip_id` и составные FK для проверки принадлежности сегмента клипу сессии.
- T0.2 подтверждено: Celery общий soft/hard timeout 300s/330s; ML-specific limits уточняются перед T2.x.
- T0.2: defaults `CELERY_TASK_SOFT_TIME_LIMIT=300` и `CELERY_TASK_TIME_LIMIT=330` можно переопределять env. `CELERY_REDIS_VISIBILITY_TIMEOUT=360` должен быть больше hard limit, чтобы late-ack задачи не становились доступными повторно до завершения.
- Для T2.x принято: каждая ML-задача задаёт собственные soft и hard time limits.
- Для T0.3 подтверждено в чате: 5 login failures за 15 минут; лимиты ведутся отдельно по IP и email. JWT-cookie HttpOnly, SameSite=Lax, 24 часа; CSRF — signed double-submit cookie + `X-CSRF-Token`; production secure-cookie default true, локальный bootstrap явно ставит false для localhost HTTP.
- T1.2 подтверждено пользователем: жалобы только авторизованные на публичные `ready` не скрытые/не удаляемые clip/dub_session, не на свои; категории copyright/inappropriate/spam/other, comment до 1000 (other обязателен); приватный/несуществующий — одинаковый 404; duplicate open возвращает существующую, после закрытия новая; статусы open/resolved/rejected; заявитель не видит статус и не отзывает; админ — users.is_admin через миграцию и локальную CLI; действия админа: список/детали жалоб, hide/unhide clip/dub, закрыть жалобу; удаления контента нет; скрытие отдельными полями, владелец не снимает; скрытое не видно другим и не получает ссылок; действия обратимы; append-only audit (кто, когда, действие, объект, причина, old/new); уведомлений нет; лимит 10 новых жалоб/час/пользователь; жалобы и аудит не чистятся автоматически; is_public можно менять в любом статусе; GET links TTL 1ч без object_key; удаление не освобождает квоту — нужна таблица резервирований; удаление без outbox: пометка is_deleting → S3 → БД, ошибка 503 и retry; processing/rendering → 409; клип с чужими дубами только снимается с публикации. Эти решения внесены в SPEC.md с разрешения пользователя.

## 6. Версии инструментов
- Проверенный toolchain проекта: Python 3.14.11 (`uv.lock`), uv 0.14.0, Node.js 26.15.1 (`.nvmrc`), npm 11.21.3, SQLAlchemy 2.1.10, Playwright 1.66.1, Chromium 161.0.8219.4; lock-файлы `py-backend/uv.lock` и `frontend/package-lock.json`.
- Контейнерные теги: postgres:19.0, redis:8.10.0, dxflrs/garage:v2.6.0, jrottenberg/ffmpeg:9.1-ubuntu (опциональный `media-tools` profile).
- Fixture: eSpeak NG 1.51.1 создал синтетическую речь; pinned `jrottenberg/ffmpeg:9.1-ubuntu` сгенерировал MP4, `ffprobe` подтвердил 2.435011 секунды.
- T0.3 добавлены pinned backend auth dependencies: pwdlib 0.4.2 + argon2-cffi 25.1.0, PyJWT 2.15.1, redis-py 8.2.1 (`pyproject.toml`/`uv.lock`).

## 7. Запуск окружения и тестов
- Подготовка: установить uv 0.14.0 и Node из `.nvmrc` (или позволить `scripts/ensure-node.sh` скачать pinned Node); `.env` создаётся автоматически через `scripts/bootstrap_env.py` при `make test` или `make infra-up` с mode 600; `.env.example` — только справочник, копировать его в `.env` нельзя. Для rootless Podman сервисный скрипт сам запускает user socket.
- Полный запуск: `make test`; отдельно инфраструктура: `make infra-up`, остановка без удаления данных: `make infra-down`.
- T0.2 targeted до новой visibility assertion прошёл 8 tests на Garage/Redis; текущий полный прогон после visibility update прошёл 16 pytest.
- Новая visibility assertion: red run 1 failed с отсутствующим `visibility_timeout`; после реализации Celery tests — 3 passed.
- Последний выполненный полный `make test` в чистом snapshot `/tmp/dubflow-clean-checkout-h01-r1`: backend Ruff — All checks passed, pytest — 4 passed; frontend Vitest — 1 passed, Biome, TypeScript и Next production build прошли. ML real-model tests не запускались; только import-check без моделей выполнен в чистом контейнере.
- T0.1: целевая команда `set -a && . ./.env && set +a && cd py-backend && uv run --locked pytest tests/integration/test_database_schema.py -q` — 4 passed; включает round-trip/re-upgrade и сравнение PostgreSQL schema с ORM metadata.
- T0.1 full `make test` после H-02/H-03 прошёл: pytest 8 passed, frontend Vitest 1 passed, Biome, TypeScript и Next build успешны.
- T0.2 полный `make test` до H-04/H-05 остановился в Ruff на E501 (`app/celery_app.py`, `tests/integration/test_storage_service.py`) и I001 (`app/main.py`), до pytest/frontend. После H-04/H-05 полный `make test` из корня прошёл: Ruff — All checks passed; pytest — 16 passed, 1 warning (`StarletteDeprecationWarning` про `httpx`/`httpx2` в `test_fastapi_health_route`, не блокирует); frontend Vitest — 1 passed, Biome, TypeScript и Next production build прошли. ML real-model tests не запускались.
- После добавления Redis visibility config полный `make test` прошёл: pytest 16 passed и весь frontend test/lint/typecheck/build успешен; slow/ML real-model tests не запускались.
- T0.3 targeted команда `cd py-backend && uv run --locked pytest tests/integration/test_auth.py -q` прошла: 7 passed, 1 известное Starlette/httpx предупреждение. Ruff check/format и `uv lock --check` прошли.
- Последний полный `make test` после bootstrap edge-case fix: Ruff — All checks passed; pytest — 23 passed (1 предупреждение Starlette/httpx); Vitest — 1 passed; Biome, TypeScript и Next production build прошли. ML real-model tests не запускались.
- Последний полный прогон после T0.4: Ruff — All checks passed; pytest — 27 passed (1 Starlette/httpx warning); Vitest — 3 passed; Biome, TypeScript, Next build прошли. ML real-model tests не запускались.
- T1.1 после написания handoff: red-этап `tests/integration/test_clip_upload.py` — 13 failed (первый `POST /api/clips/upload-url` вернул `405 Method Not Allowed` из-за отсутствия routes). После реализации targeted `tests/integration/test_clip_upload.py tests/integration/test_database_schema.py` — 17 passed (1 Starlette/httpx warning); `ruff check` и `ruff format --check` — успешно; targeted Vitest `src/openapi-contract.test.ts` — 3 passed. Полный `make test` — exit 0: Ruff All checks passed, pytest 40 passed (1 Starlette/httpx warning), Vitest 2 files / 4 tests passed, Biome 12 files без исправлений, `tsc --noEmit` и Next production build успешны; slow/ML real-model тесты не запускались, коммит не создан.
- T1.1 review regression: до исправления две проверки клиентского SHA hint падали, потому что `clips.sha256` получал недоверенное значение; после удаления присваивания — 2 passed. Затем полный `make test` повторно завершился с exit 0: Ruff passed, pytest 40 passed (1 известное Starlette/httpx warning), Vitest 4 passed, Biome, TypeScript и Next production build прошли. ML real-model tests не запускались; коммит не создан.
- T1.2 review regression: публичные details раскрывали диагностический `error_message`; тест упал на этом assertion до fix. После ограничения поля владельцем `tests/integration/test_t12_library.py` — 4 passed; повторный `make test` — Ruff passed, pytest 59 passed (1 известное Starlette/httpx warning), Vitest 5 passed, Biome/TypeScript/Next build прошли. ML real-model tests и hosted CI не запускались.
- В fresh clean snapshot автоматически создан `.env` (mode 600); полный `make test` прошёл. GitHub Secret Scanning предварительно не обнаруживал секретов в `.env.example` и скриптах; перед коммитом выполняется финальный staged review.
- Сырой снимок HTTP-ответов Garage 2.6.0 (заголовки показаны как пары name/value):
  - Origin `http://localhost:3000`: OPTIONS `200`, `Access-Control-Allow-Origin: http://localhost:3000`, methods `GET, PUT, HEAD`, headers `*`, expose `ETag`; GET `200`, HEAD `200`, PUT `200`, все три имеют ACAO `http://localhost:3000` и expose `ETag`.
  - Origin `https://not-allowed.example`: OPTIONS `403`, headers `content-type: application/xml`, `access-control-allow-origin: *`, `content-length: 225`, `date: Wed, 23 Dec 2026 11:52:38 GMT`; GET `200`, HEAD `200`, PUT `200`, ни один не имеет `Access-Control-Allow-Origin`.
- Время приведено из свежего сырого ответа, UTC; секреты и подписанные URL в этот файл не включены.
- Адресный прогон CORS после добавления Playwright: 2 passed (raw-header assertions и headless Chromium).

## 8. Не работает, не проверено или сделано наполовину
- Headless Chromium проверен локально; CI workflow настроен на `playwright install --with-deps chromium` и генерацию `.env` через `scripts/bootstrap_env.py`, но сам hosted GitHub Actions run не запускался.
- Поиск `-iname spec.md` вернул ровно `./SPEC.md`; отдельного `spec.md` нет.
- CORS пункты 1–3 прошли локально: denied OPTIONS 403, обычные чужие GET/HEAD/PUT без ACAO, browser разрешённого и чужого Origin дал ожидаемые результаты.
- T0.2 проверена полным прогоном после visibility update; H-04/H-05 приняты.
- T0.3 auth не проверялась отдельным headless-браузерным E2E; API cookie/CSRF/CORS behavior проверен integration-тестами. Hosted GitHub Actions run не запускался.
- OpenAPI snapshot описывает только реально реализованные на текущем этапе routes; будущие F1/F5/F6/F7 endpoints не реализованы и поэтому пока не включены.
- Frontend mock API проверен Vitest/TypeScript, но браузерное UI пока не подключает его как service worker или замену `fetch`; его можно напрямую инжектировать как fetch mock.
- T1.1 review: physical deletion previously risked freeing same-day quota because quota counted `clips` rows; T1.2 resolves this with `clip_upload_reservations` (FK `clip_id` SET NULL) so reservations persist after physical clip deletion. Migration 0003 backfills reservations for existing clips.
- T1.2: slow/ML real-model tests не запускались (`make test` использует `-m "not slow"`); hosted CI не запускался; frontend UI отсутствует по scope. Двухшаговое удаление сознательно не использует durable outbox: при сбое S3/БД возвращается 503 с `is_deleting=true`, повторный DELETE продолжает очистку (объекты идемпотентны, отсутствующие считаются удалёнными).

## 9. Открытые вопросы
- До этапа T2.4 спросить провайдера LLM.
- Перед T2.x спросить таймауты ML.
- Перед T2.1–T2.2 спросить решение по лицензиям моделей.
- Если ML-пакеты не установятся или не импортируются на Python 3.14, зафиксировать проверяемую причину и спросить пользователя о версии Python; не менять pinned version до ответа.