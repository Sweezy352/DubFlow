import os

from celery import Celery

soft_time_limit = int(os.environ.get("CELERY_TASK_SOFT_TIME_LIMIT", "300"))
time_limit = int(os.environ.get("CELERY_TASK_TIME_LIMIT", "330"))
visibility_timeout = int(os.environ.get("CELERY_REDIS_VISIBILITY_TIMEOUT", "360"))
if soft_time_limit <= 0 or time_limit <= soft_time_limit:
    raise ValueError(
        "Celery task time limits must be positive and hard limit greater than soft limit"
    )
if visibility_timeout <= time_limit:
    raise ValueError("Redis visibility timeout must exceed the Celery hard task time limit")

redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
celery_app = Celery(
    "dubflow",
    broker=redis_url,
    backend=redis_url,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_default_queue="dubflow",
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=soft_time_limit,
    task_time_limit=time_limit,
    broker_transport_options={"visibility_timeout": visibility_timeout},
)
