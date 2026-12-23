import os
import uuid

import boto3
import httpx
import pytest
from botocore.config import Config
from botocore.exceptions import ClientError
from redis import Redis

from app.celery_app import celery_app
from app.main import app
from app.services.s3 import S3Storage
from app.workers.tasks import enqueue_clip_processing

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def storage():
    client = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    instance = S3Storage(client, os.environ["S3_BUCKET"])
    instance.configure_cors(os.environ["CORS_ALLOWED_ORIGINS"].split(","))
    return instance


def test_storage_service_presigned_put_head_get(storage):
    key = f"test/service-{uuid.uuid4()}.txt"
    body = b"direct-to-garage"
    put_url = storage.presigned_put(key, "text/plain")
    try:
        response = httpx.put(
            put_url, content=body, headers={"Content-Type": "text/plain"}, timeout=20
        )
        assert response.status_code == 200
        metadata = storage.head_object(key)
        assert metadata["ContentLength"] == len(body)
        assert metadata["ContentType"] == "text/plain"

        get_url = storage.presigned_get(key)
        get_response = httpx.get(get_url, timeout=20)
        assert get_response.status_code == 200
        assert get_response.content == body
    finally:
        storage.delete_object(key)


def test_storage_service_configures_explicit_cors_with_etag(storage):
    cors = storage.client.get_bucket_cors(Bucket=storage.bucket)["CORSRules"][0]
    assert cors["AllowedOrigins"] == ["http://localhost:3000"]
    assert set(cors["AllowedMethods"]) == {"GET", "PUT", "HEAD"}
    assert cors["ExposeHeaders"] == ["ETag"]


def test_storage_service_multipart_completion_and_abort(storage):
    complete_key = f"test/multipart-complete-{uuid.uuid4()}.bin"
    abort_key = f"test/multipart-abort-{uuid.uuid4()}.bin"
    first_part = b"a" * (5 * 1024 * 1024)
    last_part = b"last"
    upload_id = storage.create_multipart_upload(complete_key, "application/octet-stream")
    try:
        parts = []
        for number, payload in enumerate((first_part, last_part), start=1):
            part_url = storage.presigned_upload_part(complete_key, upload_id, number)
            response = httpx.put(part_url, content=payload, timeout=30)
            assert response.status_code == 200
            parts.append({"PartNumber": number, "ETag": response.headers["etag"]})

        storage.complete_multipart_upload(complete_key, upload_id, parts)
        assert storage.head_object(complete_key)["ContentLength"] == len(first_part) + len(
            last_part
        )

        aborted_upload_id = storage.create_multipart_upload(abort_key, "application/octet-stream")
        storage.abort_multipart_upload(abort_key, aborted_upload_id)
        with pytest.raises(ClientError) as error:
            storage.head_object(abort_key)
        assert error.value.response["ResponseMetadata"]["HTTPStatusCode"] == 404
    finally:
        storage.delete_object(complete_key)


def test_celery_enqueues_clip_processing_in_redis():
    redis_client = Redis.from_url(os.environ["REDIS_URL"])
    queue_name = celery_app.conf.task_default_queue
    initial_count = redis_client.llen(queue_name)
    task_id = enqueue_clip_processing(str(uuid.uuid4()))
    try:
        assert task_id
        assert redis_client.llen(queue_name) == initial_count + 1
    finally:
        redis_client.lpop(queue_name)
        redis_client.close()


def test_fastapi_health_route():
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
