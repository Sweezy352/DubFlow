import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import boto3
import httpx
import pytest
from botocore.config import Config
from botocore.exceptions import ConnectionClosedError, EndpointConnectionError
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def s3_client():
    client = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        region_name=os.environ["S3_REGION"],
        aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    last_error = None
    for _ in range(60):
        try:
            client.list_buckets()
            return client
        except (ConnectionClosedError, EndpointConnectionError) as error:
            last_error = error
            time.sleep(0.5)
    raise RuntimeError("Garage did not become available") from last_error


@pytest.fixture(scope="module")
def cors_configured_bucket(s3_client):
    bucket = os.environ["S3_BUCKET"]
    origins = [
        origin.strip()
        for origin in os.environ["CORS_ALLOWED_ORIGINS"].split(",")
        if origin.strip()
    ]
    s3_client.put_bucket_cors(
        Bucket=bucket,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": origins,
                    "AllowedMethods": ["GET", "PUT", "HEAD"],
                    "AllowedHeaders": ["*"],
                    "ExposeHeaders": ["ETag"],
                    "MaxAgeSeconds": 3600,
                }
            ]
        },
    )
    return bucket, origins


@pytest.fixture(scope="module")
def browser_origin_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<!doctype html><title>CORS test origin</title>")

        def log_message(self, format, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 3000), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_presigned_put_get_and_range(s3_client, cors_configured_bucket):
    bucket, _ = cors_configured_bucket
    key = "test/presigned-range.bin"
    payload = b"direct-to-garage"
    put_url = s3_client.generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket, "Key": key, "ContentType": "application/octet-stream"},
        ExpiresIn=120,
    )

    try:
        put_response = httpx.put(
            put_url,
            content=payload,
            headers={"Content-Type": "application/octet-stream"},
            timeout=20,
        )
        assert put_response.status_code == 200
        assert s3_client.head_object(Bucket=bucket, Key=key)["ContentLength"] == len(payload)

        get_url = s3_client.generate_presigned_url(
            "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=120
        )
        range_response = httpx.get(get_url, headers={"Range": "bytes=2-7"}, timeout=20)
        assert range_response.status_code == 206
        assert range_response.content == payload[2:8]

        options_response = httpx.options(
            f"{os.environ['S3_ENDPOINT_URL']}/{bucket}/{key}",
            headers={
                "Origin": os.environ["CORS_ALLOWED_ORIGINS"].split(",")[0].strip(),
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type",
            },
            timeout=20,
        )
        assert options_response.status_code in {200, 204}
        assert options_response.headers["access-control-allow-origin"] == os.environ[
            "CORS_ALLOWED_ORIGINS"
        ].split(",")[0].strip()
        assert "etag" in options_response.headers["access-control-expose-headers"].lower()

        denied_response = httpx.options(
            f"{os.environ['S3_ENDPOINT_URL']}/{bucket}/{key}",
            headers={
                "Origin": "https://not-allowed.example",
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "content-type",
            },
            timeout=20,
        )
        assert not 200 <= denied_response.status_code < 300

        for method, operation, params, body in (
            ("GET", "get_object", {}, None),
            ("HEAD", "head_object", {}, None),
            (
                "PUT",
                "put_object",
                {"ContentType": "application/octet-stream"},
                b"foreign-origin",
            ),
        ):
            request_headers = {"Origin": "https://not-allowed.example"}
            if method == "PUT":
                request_headers["Content-Type"] = "application/octet-stream"
            request_url = s3_client.generate_presigned_url(
                operation,
                Params={"Bucket": bucket, "Key": key, **params},
                ExpiresIn=120,
            )
            response = httpx.request(
                method, request_url, headers=request_headers, content=body, timeout=20
            )
            assert response.status_code == 200
            assert response.headers.get("access-control-allow-origin") not in {
                "*",
                "https://not-allowed.example",
            }
    finally:
        s3_client.delete_object(Bucket=bucket, Key=key)


def test_headless_browser_allows_only_configured_cors_origin(
    s3_client, cors_configured_bucket, browser_origin_server
):
    bucket, allowed_origins = cors_configured_bucket
    assert "http://localhost:3000" in allowed_origins
    key = "test/browser-cors.txt"
    initial_body = b"before-browser-put"
    s3_client.put_object(Bucket=bucket, Key=key, Body=initial_body, ContentType="text/plain")
    put_url = s3_client.generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket, "Key": key, "ContentType": "text/plain"},
        ExpiresIn=120,
    )
    get_url = s3_client.generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=120
    )

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto("http://localhost:3000")
                allowed_result = page.evaluate(
                    """async ({putUrl, getUrl}) => {
                      const put = await fetch(putUrl, {
                        method: "PUT",
                        headers: {"Content-Type": "text/plain"},
                        body: "browser-put",
                      });
                      const etag = put.headers.get("etag");
                      const get = await fetch(getUrl);
                      return {
                        putStatus: put.status,
                        etag,
                        getStatus: get.status,
                        body: await get.text(),
                      };
                    }""",
                    {"putUrl": put_url, "getUrl": get_url},
                )
                assert allowed_result == {
                    "putStatus": 200,
                    "etag": allowed_result["etag"],
                    "getStatus": 200,
                    "body": "browser-put",
                }
                assert allowed_result["etag"]

                page.goto("http://127.0.0.1:3000")
                denied_result = page.evaluate(
                    """async ({putUrl, getUrl}) => {
                      const outcomes = {};
                      for (const [name, request] of Object.entries({
                        get: () => fetch(getUrl),
                        put: () => fetch(putUrl, {
                          method: "PUT",
                          headers: {"Content-Type": "text/plain"},
                          body: "foreign-browser-put",
                        }),
                      })) {
                        try {
                          const response = await request();
                          outcomes[name] = {blocked: false, status: response.status};
                        } catch (error) {
                          outcomes[name] = {blocked: true, name: error.name};
                        }
                      }
                      return outcomes;
                    }""",
                    {"putUrl": put_url, "getUrl": get_url},
                )
                assert denied_result == {
                    "get": {"blocked": True, "name": "TypeError"},
                    "put": {"blocked": True, "name": "TypeError"},
                }
                assert s3_client.get_object(Bucket=bucket, Key=key)["Body"].read() == b"browser-put"
            finally:
                browser.close()
    finally:
        s3_client.delete_object(Bucket=bucket, Key=key)


def test_presigned_multipart_upload(s3_client, cors_configured_bucket):
    bucket, _ = cors_configured_bucket
    key = "test/multipart.bin"
    parts_data = [b"a" * (5 * 1024 * 1024), b"final-part"]
    upload = s3_client.create_multipart_upload(
        Bucket=bucket, Key=key, ContentType="application/octet-stream"
    )
    completed = False
    try:
        uploaded_parts = []
        for part_number, body in enumerate(parts_data, start=1):
            part_url = s3_client.generate_presigned_url(
                "upload_part",
                Params={
                    "Bucket": bucket,
                    "Key": key,
                    "UploadId": upload["UploadId"],
                    "PartNumber": part_number,
                },
                ExpiresIn=120,
            )
            response = httpx.put(part_url, content=body, timeout=30)
            assert response.status_code == 200
            uploaded_parts.append({"PartNumber": part_number, "ETag": response.headers["etag"]})

        s3_client.complete_multipart_upload(
            Bucket=bucket,
            Key=key,
            UploadId=upload["UploadId"],
            MultipartUpload={"Parts": uploaded_parts},
        )
        completed = True
        assert s3_client.head_object(Bucket=bucket, Key=key)["ContentLength"] == sum(
            len(part) for part in parts_data
        )
    finally:
        if not completed:
            s3_client.abort_multipart_upload(
                Bucket=bucket, Key=key, UploadId=upload["UploadId"]
            )
        s3_client.delete_object(Bucket=bucket, Key=key)
