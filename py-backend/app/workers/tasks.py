from app.celery_app import celery_app


@celery_app.task(
    name="dubflow.process_clip",
    max_retries=3,
    autoretry_for=(Exception,),
    retry_backoff=True,
)
def process_clip(clip_id):
    raise NotImplementedError("Clip processing will be implemented in later tasks.")


def enqueue_clip_processing(clip_id):
    result = process_clip.apply_async(args=[clip_id])
    return result.id
