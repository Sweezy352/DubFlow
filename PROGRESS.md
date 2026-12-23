# DubFlow — ход разработки

## 1. Текущая задача и статус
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
- Показать пользователю финальные `git status` и `git diff --cached --stat`, дождаться «ок» и создать T0.0/H-01 commit без push. Push и T0.1 не выполнять.

## 3. Выполненные задачи и подзадачи PLAN.md
- T0.0: каркас инфраструктуры, lock-файлы, CI, короткие собственные тестовые медиа, браузерный CORS и S3 smoke-тесты завершены.
- T0.0: Garage 2.6.0, PostgreSQL 19.0 и Redis 8.10.0 поднимались rootless Podman Compose.
- T0.0: presigned PUT/GET, multipart upload (часть 5 MiB плюс последняя часть), Range, разрешённый CORS origin и доступность ETag проверены; неизвестный Origin тогда получил 403, но с `Access-Control-Allow-Origin: *`.
- Вне PLAN-задач: H-01 — исправление CI, синхронизация документации по `.env`, игнорирование swap-файлов и повторный clean-snapshot прогон `make test`; подтверждённые решения ранее добавлены в `SPEC.md`; этот прогресс не означает завершения T0.0.

## 4. Созданные и изменённые файлы с назначением
- `SKILL.md` — переименованный канонический файл инструкций; добавлены требования к ведению этого файла.
- `SPEC.md` — переименованный канонический файл спецификации; внесены подтверждённые решения и уточнён критерий CORS.
- `PLAN.md` — переименованный канонический файл плана.
- `PROGRESS.md` — текущий проверяемый статус и следующий шаг.
- `.env.example`, `.gitignore`, `.python-version`, `.nvmrc`, `Makefile`, `README.md`, `docker-compose.yml` — конфигурация локальной разработки и документы запуска.
- `scripts/infra.sh`, `scripts/render_garage_config.py`, `scripts/test.sh` — генерация локальной конфигурации Garage, управление сервисами, общий прогон.
- `.github/workflows/ci.yml` — CI с генерацией `.env` через `scripts/bootstrap_env.py`.
- `OPENCODE_REPORT.md` — протокол выполнения и логи H-01.
- `py-backend/pyproject.toml`, `py-backend/uv.lock` — backend-зависимости, extra ML и lock.
- `py-backend/tests/test_toolchain.py`, `py-backend/tests/integration/test_garage_s3.py` — версия Python и S3 smoke-тесты.
- `py-backend/tests/fixtures/synthetic-speech.wav`, `synthetic-speech.mp4`, `speech-annotation.json` — короткий синтетический голос, тест-видео и разметка.
- `frontend/package.json`, `package-lock.json`, `.npmrc`, `.gitignore`, `biome.json`, `next-env.d.ts`, `tsconfig.json`, `vitest.config.ts`, `src/app/layout.tsx`, `src/app/page.tsx`, `src/toolchain.test.ts` — минимальная frontend-заготовка, тесты и lock.

## 5. Решения и подтверждённые значения
- Подтверждено пользователем: 24 ч для uploading-cleanup; GET URL 1 ч; PUT URL 15 мин; форматы mp4/webm/mkv; лимит 1 GiB/20 минут; квота 10 загрузок/сутки/пользователь; дорожки ±50 ms; пауза >2 s; pyannote.audio; stretch 0.85–1.15×; -16 LUFS и true peak ≤ -1 dBTP.
- Подтверждено пользователем: JWT в HttpOnly cookie, SameSite=Lax, срок 24 ч и CSRF-защита; RFC 9457 problem+json; пагинация 20/100, новые первыми; source languages ja/en/ru/ko/zh, target ru/en; клипы с чужими дублями только скрывать; CORS origins из env, локально http://localhost:3000.
- S3 для разработки — Garage; proxy запрещён.
- Технологический выбор по официальной документации и совместимости: Python 3.14.11, uv 0.14.0, Node.js 26.15.1 LTS, PostgreSQL 19.0, Redis 8.10.0, Garage 2.6.0; frontend Next 16.5.3, React 19.3.1, Vitest 5.1.2, Vite 8.4.5, TypeScript 6.0.3, Biome 2.6.12; backend FastAPI 0.168.4, Celery 5.7.0, Alembic 1.20.1, boto3 1.45.7, psycopg 3.3.10, pytest 9.2.0, Ruff 0.17.8.
- ML lock: Demucs 4.1.0, Silero VAD 6.3, pyannote.audio 4.2.0, PySceneDetect 0.7.4, faster-whisper 1.2.1, Torch/TorchAudio 2.11.0, TorchCodec 0.17.0. Все extras установлены и импортированы в чистом Linux/Python 3.14.11 контейнере; модели не загружались.
- Intel macOS исключён из `uv`-матрицы: ограничение Demucs там требует Torch <2.3, а pyannote.audio — Torch >=2.8.

## 6. Версии инструментов
- Проверенный toolchain проекта: Python 3.14.11 (`uv.lock`), uv 0.14.0, Node.js 26.15.1 (`.nvmrc`), npm 11.21.3, Playwright 1.66.1, Chromium 161.0.8219.4; lock-файлы `py-backend/uv.lock` и `frontend/package-lock.json`.
- Контейнерные теги: postgres:19.0, redis:8.10.0, dxflrs/garage:v2.6.0, jrottenberg/ffmpeg:9.1-ubuntu (опциональный `media-tools` profile).
- Fixture: eSpeak NG 1.51.1 создал синтетическую речь; pinned `jrottenberg/ffmpeg:9.1-ubuntu` сгенерировал MP4, `ffprobe` подтвердил 2.435011 секунды.

## 7. Запуск окружения и тестов
- Подготовка: установить uv 0.14.0 и Node из `.nvmrc` (или позволить `scripts/ensure-node.sh` скачать pinned Node); `.env` создаётся автоматически через `scripts/bootstrap_env.py` при `make test` или `make infra-up` с mode 600; `.env.example` — только справочник, копировать его в `.env` нельзя. Для rootless Podman сервисный скрипт сам запускает user socket.
- Полный запуск: `make test`; отдельно инфраструктура: `make infra-up`, остановка без удаления данных: `make infra-down`.
- Последний выполненный полный `make test` в чистом snapshot `/tmp/dubflow-clean-checkout-h01-r1`: backend Ruff — All checks passed, pytest — 4 passed; frontend Vitest — 1 passed, Biome, TypeScript и Next production build прошли. ML real-model tests не запускались; только import-check без моделей выполнен в чистом контейнере.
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
- H-01 готов к проверке: `git status` и `git diff --cached --stat` показаны пользователю; commit не создавался, push не выполнялся. Ждём «ок» пользователя. Старые тесты H-01 не менял.

## 9. Открытые вопросы
- До этапа T2.4 спросить провайдера LLM.
- Перед T2.x спросить таймауты ML.
- Перед T1.2 спросить требования к жалобам и администрированию.
- Перед T2.1–T2.2 спросить решение по лицензиям моделей.
- Если ML-пакеты не установятся или не импортируются на Python 3.14, зафиксировать проверяемую причину и спросить пользователя о версии Python; не менять pinned version до ответа.