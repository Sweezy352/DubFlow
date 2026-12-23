from app.celery_app import celery_app


def test_celery_uses_redis_with_retry_and_timeout_defaults():
    assert celery_app.conf.broker_url.endswith("/0")
    assert celery_app.conf.result_backend.endswith("/0")
    assert celery_app.conf.task_soft_time_limit == 300
    assert celery_app.conf.task_time_limit == 330
    assert celery_app.conf.task_acks_late
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.broker_transport_options["visibility_timeout"] == 360
    assert (
        celery_app.conf.broker_transport_options["visibility_timeout"]
        > celery_app.conf.task_time_limit
    )


def test_clip_processing_task_is_registered_with_three_retries():
    from app.workers.tasks import process_clip

    assert process_clip.name == "dubflow.process_clip"
    assert process_clip.max_retries == 3
    assert process_clip.autoretry_for == (Exception,)
    assert process_clip.retry_backoff


def test_worker_includes_the_clip_task_module():
    assert "app.workers.tasks" in celery_app.conf.include
