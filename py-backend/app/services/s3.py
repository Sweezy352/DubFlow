from collections.abc import Sequence


class S3Storage:
    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_environment(cls):
        import os

        import boto3
        from botocore.config import Config

        required = (
            "S3_ENDPOINT_URL",
            "S3_REGION",
            "S3_BUCKET",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
        )
        missing = [key for key in required if not os.environ.get(key)]
        if missing:
            raise RuntimeError(f"Missing required S3 configuration: {', '.join(missing)}")

        client = boto3.client(
            "s3",
            endpoint_url=os.environ["S3_ENDPOINT_URL"],
            region_name=os.environ["S3_REGION"],
            aws_access_key_id=os.environ["AWS_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["AWS_SECRET_ACCESS_KEY"],
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            ),
        )
        return cls(client, os.environ["S3_BUCKET"])

    def presigned_put(self, key, content_type, expires_in=900):
        if not content_type:
            raise ValueError("content_type must not be empty")
        return self.client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=expires_in,
        )

    def presigned_get(self, key, expires_in=3600):
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )

    def head_object(self, key):
        return self.client.head_object(Bucket=self.bucket, Key=key)

    def create_multipart_upload(self, key, content_type):
        if not content_type:
            raise ValueError("content_type must not be empty")
        response = self.client.create_multipart_upload(
            Bucket=self.bucket, Key=key, ContentType=content_type
        )
        return response["UploadId"]

    def presigned_upload_part(self, key, upload_id, part_number, expires_in=900):
        if not 1 <= part_number <= 10_000:
            raise ValueError("part_number must be between 1 and 10000")
        return self.client.generate_presigned_url(
            "upload_part",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "UploadId": upload_id,
                "PartNumber": part_number,
            },
            ExpiresIn=expires_in,
        )

    def complete_multipart_upload(self, key, upload_id, parts: Sequence[dict]):
        if not parts:
            raise ValueError("at least one uploaded part is required")
        part_numbers = [part.get("PartNumber") for part in parts]
        if (
            any(not isinstance(number, int) or not 1 <= number <= 10_000 for number in part_numbers)
            or part_numbers != sorted(set(part_numbers))
            or any(not part.get("ETag") for part in parts)
        ):
            raise ValueError("parts must have unique, ascending part numbers and ETags")
        return self.client.complete_multipart_upload(
            Bucket=self.bucket,
            Key=key,
            UploadId=upload_id,
            MultipartUpload={"Parts": list(parts)},
        )

    def abort_multipart_upload(self, key, upload_id):
        return self.client.abort_multipart_upload(
            Bucket=self.bucket, Key=key, UploadId=upload_id
        )

    def configure_cors(self, origins):
        allowed_origins = [origin.strip() for origin in origins if origin.strip()]
        if not allowed_origins or "*" in allowed_origins:
            raise ValueError("CORS must have explicit allowed origins")
        return self.client.put_bucket_cors(
            Bucket=self.bucket,
            CORSConfiguration={
                "CORSRules": [
                    {
                        "AllowedOrigins": allowed_origins,
                        "AllowedMethods": ["GET", "PUT", "HEAD"],
                        "AllowedHeaders": ["*"],
                        "ExposeHeaders": ["ETag"],
                        "MaxAgeSeconds": 3600,
                    }
                ]
            },
        )

    def delete_object(self, key):
        return self.client.delete_object(Bucket=self.bucket, Key=key)
