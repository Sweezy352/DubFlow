# Спецификация продукта: Интерактивная система дубляжа (DubFlow)

## 1. Общее описание
Веб-платформа с общей библиотекой сцен. Пользователь загружает видеофрагмент (аниме, фильм, геймплей), система вырезает неинформативные участки, оставляя диалоги, и делает переведённые субтитры. Пользователь озвучивает реплики через микрофон. Обработанная сцена попадает в библиотеку (если она публичная): другие пользователи смотрят готовые дубли и записывают свои версии без повторной обработки видео.

> Значения с пометкой **(предл.)** — предложенные значения по умолчанию. Их нужно подтвердить; хранить в конфиге, а не в коде.

## 2. Ключевые архитектурные правила

### 2.1. Работа с S3 (Direct-to-S3)
* **Строгое правило:** байты медиафайлов **никогда не проходят через API-сервер (FastAPI)**. Воркеры читают и пишут S3 напрямую.
* **Загрузка:** клиент получает `Presigned PUT URL`; для файлов >100 МБ — `S3 Multipart Upload` (части по 8 МБ, минимум S3 для всех частей, кроме последней, — 5 МиБ). После загрузки клиент вызывает endpoint подтверждения, сервер проверяет объект через `HEAD` (наличие, размер, `Content-Type`). При несовпадении объект удаляется.
* **Проверка содержимого:** `HEAD` не доказывает, что это видео, и не проверяет хэш. Воркер первым шагом проверяет файл через `ffprobe` (контейнер, кодеки, длительность, наличие аудиодорожки) и сам вычисляет `sha256`.
* **Незавершённые загрузки:** в AWS S3 — lifecycle `AbortIncompleteMultipartUpload`. Garage проверяется для этого поведения отдельно; записи `clips` в статусе `uploading` старше 24 ч удаляет периодическая задача.
* **Чтение/стриминг:** сервер проверяет права и выдаёт `Presigned GET URL` (поддерживает HTTP `Range`). TTL: GET — 1 ч, PUT — 15 мин; клиент умеет запросить новую ссылку.
* **CORS:** origin фронтенда задаются через `CORS_ALLOWED_ORIGINS`; значение для локальной разработки — `http://localhost:3000`. Клиенту доступен `ETag` через `ExposeHeaders`. Preflight с чужого origin не получает 2xx; ответы GET/PUT/HEAD с чужим `Origin` не содержат `Access-Control-Allow-Origin` со значением этого origin или `*`; браузер разрешает чтение и загрузку только с разрешённого origin.
* **Ключи** генерирует только сервер. В БД хранится **только `object_key`**:
  * `raw/clips/{clip_id}/{uuid}.{ext}`
  * `processed/clips/{clip_id}/video.mp4`, `bg.wav`, `vocals.wav`, `thumb.jpg`
  * `takes/{session_id}/{segment_id}_{uuid}.{webm|m4a|ogg}`
  * `renders/{session_id}/final.mp4`

### 2.2. Права доступа
* Гость: смотрит публичные сцены и публичные готовые дубли.
* Авторизованный пользователь: загружает клипы, создаёт дубли.
* Приватный клип или дубль видит только владелец; для чужих — ответ `404`, чтобы не раскрывать существование.
* Изменять и удалять объект может только владелец.

### 2.3. База данных (PostgreSQL)
* Все PK — `uuid NOT NULL DEFAULT gen_random_uuid()`. Все даты — `timestamptz NOT NULL DEFAULT now()`; приложение и соединения работают в UTC. Это хранит момент времени независимо от отображаемой timezone.
* `users`: `id`, `username` (NOT NULL, unique), `email` (NOT NULL, unique), `password_hash` (NOT NULL), `created_at` (NOT NULL).
* `clips`: `id`, `author_id` (NOT NULL), `title` (NOT NULL), `source_type` (NOT NULL: `anime`/`movie`/`game`), `original_lang` (NOT NULL), `target_lang` (NOT NULL), `duration_ms`, `status` (NOT NULL: `uploading`/`processing`/`ready`/`failed`), `error_message`, `is_public` (NOT NULL), `sha256`, `source_key` (NOT NULL), `video_key`, `background_audio_key`, `vocals_audio_key`, `thumbnail_key`, `created_at` (NOT NULL).
  * Defaults: `status='uploading'`, `is_public=false`, `created_at=now()`. `duration_ms`, trusted `sha256`, `error_message` and processed object keys are nullable until known; a supplied duration must be positive. SHA-256 index is non-unique; visibility-aware deduplication remains application logic.
* `clip_segments`: `id`, `clip_id` (NOT NULL), `order_index` (NOT NULL), `source_start_ms`/`source_end_ms` (NOT NULL), `start_ms`/`end_ms` (NOT NULL), `speaker_label`, `original_text`.
  * `source_*` — время в исходнике; `start_ms`/`end_ms` — время в нарезанном клипе (по нему работают плеер, запись и рендер).
  * Unique (`clip_id`, `order_index`); `order_index >= 0`, `source_end_ms > source_start_ms`, `end_ms > start_ms`. `speaker_label` и `original_text` nullable до диаризации и ASR.
* `clip_translations`: `id`, `segment_id` (NOT NULL), `lang_code` (NOT NULL), `translated_text` (NOT NULL); unique (`segment_id`, `lang_code`).
* `dub_sessions`: `id`, `clip_id` (NOT NULL), `user_id` (NOT NULL), `target_lang` (NOT NULL), `selected_role` (`speaker_label` или NULL = все), `sync_mode` (NOT NULL: `timed`/`free`), `status` (NOT NULL: `draft`/`rendering`/`ready`/`failed`), `error_message`, `result_video_key`, `is_public` (NOT NULL), `created_at` (NOT NULL).
  * Defaults: `sync_mode='timed'`, `status='draft'`, `is_public=false`, `created_at=now()`.
* `dub_takes`: `id`, `session_id` (NOT NULL), `clip_id` (NOT NULL), `segment_id` (NOT NULL), `audio_key` (NOT NULL), `duration_ms`, `updated_at` (NOT NULL); unique (`session_id`, `segment_id`). `duration_ms` nullable до проверки аудио и положительно, если задан; приложение обновляет `updated_at` при изменении.
  * Для гарантии, что сегмент принадлежит клипу сессии, уникальны пары (`id`, `clip_id`) в `dub_sessions` и `clip_segments`; составные FK (`session_id`, `clip_id`) и (`segment_id`, `clip_id`) из `dub_takes` ссылаются на эти пары.
* Статусы, языки, `source_type` и `sync_mode` ограничены DB `CHECK`: `original_lang` — `ja`/`en`/`ru`/`ko`/`zh`; `target_lang` и `lang_code` — `ru`/`en`; остальные множества перечислены в соответствующих полях выше. Для ненулевых длительностей действует `CHECK (> 0)`.
* FK-индексы создаются там, где их не покрывает индекс/unique-ограничение. Индексы каталога: `(author_id, created_at DESC, id DESC)`, partial `(source_type, created_at DESC, id DESC) WHERE is_public AND status='ready'`, и `sha256` для ненулевых значений. Для дублей: `(user_id, created_at DESC)`, `(clip_id, created_at DESC)` и partial `(clip_id, created_at DESC) WHERE is_public AND status='ready'`. Публичные списки стабилизируют порядок как `created_at DESC, id DESC`.
* Удаление пользователя ограничено `RESTRICT` по клипам и сессиям. Удаление клипа каскадно удаляет его сегменты и переводы, но наличие `dub_sessions` запрещает удаление клипа через `RESTRICT`; прикладная логика сначала проверяет F5 и явно удаляет допустимые сессии. Удаление сессии каскадно удаляет takes; удаление сегмента запрещено (`RESTRICT`), пока на него ссылаются takes.

### 2.4. Общие правила API
* Ошибки возвращаются в формате `application/problem+json` по RFC 9457.
* Списки используют пагинацию: 20 элементов по умолчанию, максимум 100; порядок по умолчанию — сначала новые.
* `original_lang`: `ja`, `en`, `ru`, `ko`, `zh`; `target_lang`: `ru`, `en`.

## 3. Функциональные возможности (MVP)

### F0. Регистрация и вход
* `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/auth/me`.
* JWT хранится в `HttpOnly` cookie с `SameSite=Lax`, срок действия — 24 ч; запросы защищены от CSRF.
* Пароли хэшируются (`argon2`/`bcrypt`), на вход действует rate limit.
* **DoD:** защищённые endpoints без токена возвращают `401`; пароль не хранится и не логируется в открытом виде.

### F1. Прямая загрузка и регистрация клипа
* `POST /api/clips/upload-url`: `filename`, `content_type`, `file_size`, `sha256`, `title`, `source_type`, `original_lang`, `target_lang`, `is_public`.
* Лимиты: `mp4`/`webm`/`mkv`, до 1 ГБ, до 20 минут; квота — 10 загрузок в сутки на пользователя.
* Дедупликация по `sha256`: ссылка на готовую сцену предлагается, только если она своя или публичная. Хэш от клиента — лишь подсказка; доверенный хэш считает воркер.
* `POST /api/clips/{clip_id}/complete` (для Multipart принимает список `part_number` + `ETag`): `HEAD`, статус `processing`, задача в очередь. Повторный вызов не создаёт вторую задачу.
* `GET /api/clips/{clip_id}` отдаёт статус и текст ошибки.
* **DoD:** сервер не принимает байты видео; ссылка выдаётся только для валидных метаданных; после `complete` статус `processing` и ровно одна фоновая задача; чужой клип подтвердить нельзя.

### F2. Разделение аудиодорожек
* `Demucs` отделяет речь (`vocals`) от музыки и эффектов (`background`).
* **DoD:** длительности дорожек и исходника различаются не более чем на 50 мс; ключи записаны в `clips`.

### F3. Нарезка сцен и поиск диалогов
* Речь: `Silero VAD`, буфер 0.6 с (настраивается в пределах 0.4–0.8); пересекающиеся интервалы объединяются.
* Склейки кадров: `PySceneDetect`. Диаризация (`speaker_label`): `pyannote.audio`.
* Паузы длиннее 2 с, титры и экшен без слов вырезаются.
* Видео, `vocals` и `background` режутся **по одному и тому же списку интервалов**, иначе фон разъедется с картинкой.
* Если речь не найдена, клип получает `failed` с понятным сообщением.
* **DoD:** на эталонном ролике границы реза не попадают внутрь размеченной вручную речи; нарезанный клип не длиннее исходного и короче его, если есть длинные паузы; видео и обе дорожки совпадают по длительности (±50 мс).

### F4. Распознавание речи и перевод
* `faster-whisper` → `clip_segments.original_text`; LLM → `clip_translations`.
* Первый перевод делается на `target_lang` из загрузки. Новый язык: `POST /api/clips/{clip_id}/translations`.
* Ответ LLM проверяется: число и идентификаторы реплик совпадают с запросом. Текст реплик — это данные, а не инструкции для модели.
* **DoD:** у каждого сегмента есть `original_text` и перевод; новый язык не перенарезает видео; повторный запрос не создаёт дубликатов.

### F5. Библиотека сцен и чужие дубли
* Публичные сцены (`is_public = true`, `status = ready`), фильтр по `source_type`, пагинация.
* Страница сцены с публичными готовыми дублями (`is_public = true`, `status = ready`).
* Владелец может менять `is_public` и удалить клип или дубль (вместе с объектами в S3). Если у клипа есть чужие дубли, удаление только снимает клип с публикации (`is_public = false`); запись клипа и его объекты сохраняются.
* Кнопка «Пожаловаться» и скрытие сцены администратором (пользователи загружают чужой контент).
* **DoD:** другой пользователь видит обработанную сцену, смотрит чужой дубль и создаёт свою `dub_session` без повторной ML-обработки; приватное не видно.

### F6. Плеер и порепликовая запись
* `POST /api/dub-sessions` (`clip_id`, `target_lang`, роль, `sync_mode`).
* `POST /api/dub-sessions/{id}/takes/upload-url` → прямая загрузка в S3 → `POST .../takes/{segment_id}/complete` с `HEAD`.
* Субтитры, индикация `speaker_label`, выбор роли.
* Запись через `MediaRecorder`: формат зависит от браузера (`webm/opus`, `mp4`, `ogg`), в WAV конвертирует воркер.
* Перезапись любой фразы заменяет ключ в БД; старый объект удаляется.
* **DoD:** пользователь записывает дубли для выбранных реплик, перезаписывает любую и прослушивает вместе с видео до рендера (сведение в браузере через Web Audio); отказ в доступе к микрофону показывает понятное сообщение.

### F7. Синхронизация и финальный микс (FFmpeg)
* `POST /api/dub-sessions/{id}/render`; повторный вызов во время `rendering` не создаёт вторую задачу.
* Режим `timed`: time-stretch без изменения питча в пределах 0.85–1.15×. Короткий дубль дополняется тишиной. Если дубль не укладывается и на 1.15×, пользователю предлагают перезаписать фразу или перейти в `free`.
* Режим `free`: темп не меняется; начало по `start_ms`, наложения на следующую реплику микшируются, за конец видео звук обрезается с fade-out.
* Неозвученные реплики берутся из `vocals.wav` в тех же интервалах; под озвученными оригинальный голос не звучит.
* `background.wav` с `ducking`, `acompressor`, `loudnorm` (-16 LUFS, true peak ≤ -1 dBTP).
* Результат: MP4 (H.264 + AAC) в `renders/{session_id}/final.mp4`, статус `ready` или `failed`.
* **DoD:** MP4 доступен по `Presigned GET URL`; расхождение длительности аудио и видео ≤ 50 мс; true peak в пределах лимита.

## 4. Нефункциональные требования
* Фоновые задачи идемпотентны, имеют до 3 повторов с backoff; после исчерпания повторов статус `failed`. Временные файлы воркера удаляются.
* Общие Celery defaults настраиваются через env: soft timeout `CELERY_TASK_SOFT_TIME_LIMIT=300` секунд и hard timeout `CELERY_TASK_TIME_LIMIT=330` секунд. Для каждой ML-задачи в T2.x обязательно явно задать собственные soft/hard limits; общие defaults для ML не считаются достаточной настройкой.
* Для Redis broker при `acks_late` задаётся `CELERY_REDIS_VISIBILITY_TIMEOUT` (по умолчанию 360 секунд), значение должно быть строго больше hard task limit. Иначе Redis может вернуть ещё выполняющуюся задачу в очередь, вызвав повторный запуск. При изменении hard timeout нужно соответственно увеличить visibility timeout. Late-ack включается только для идемпотентных задач.
* FFmpeg запускается со списком аргументов (без shell); имя файла от пользователя не используется в путях и командах.
* Секреты — только в переменных окружения.

## 5. Ограничения и нецели (Out of Scope для MVP)
* **Методология:** строгий TDD по `SKILL.md`.
* **Авторские права:** пользователь сам загружает фрагмент (BYO-clip), парсинга YouTube и стримингов нет. Это не снимает вопрос о правах на публичную публикацию: правила и порядок жалоб нужно определить до запуска.
* **Вне MVP:** TTS, нейросетевой липсинк, лайки и комментарии, комнаты в реальном времени, восстановление пароля.

## 6. Технический стек
* **Backend:** Python, `FastAPI`, `PostgreSQL`, `Alembic`, `Celery` + `Redis`.
* **Storage:** S3-совместимое (в проде AWS S3 или аналог). Community-репозиторий `MinIO` заархивирован, поэтому для локальной разработки выбрать поддерживаемую альтернативу (`SeaweedFS`, `Garage`) и проверить presigned, Multipart, `Range` и CORS.
* **ML / Audio / Video:** `demucs` (поддерживаемый форк `adefossez/demucs`; лицензию весов проверить до коммерческого использования), `Silero VAD`, `pyannote.audio` (проверить условия доступа к модели), `PySceneDetect`, `faster-whisper`, LLM API, `FFmpeg`.
* **Frontend:** React / Next.js, `MediaRecorder` / Web Audio API, `wavesurfer.js`.
