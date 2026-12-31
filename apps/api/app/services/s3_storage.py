from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, status

from app.core.config import Settings, settings
from app.schemas.upload import CompletedPart, UploadPartURL


class SupabaseS3Client:
    """Thin wrapper around boto3 for Supabase S3-compatible pre-signed uploads."""

    def __init__(self, app_settings: Settings) -> None:
        self._settings = app_settings
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        missing = [
            name
            for name, val in (
                ("SUPABASE_S3_ENDPOINT", self._settings.supabase_s3_endpoint),
                ("SUPABASE_S3_ACCESS_KEY_ID", self._settings.supabase_s3_access_key_id),
                ("SUPABASE_S3_SECRET_ACCESS_KEY", self._settings.supabase_s3_secret_access_key),
                ("SUPABASE_S3_BUCKET", self._settings.supabase_s3_bucket),
            )
            if not val
        ]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Missing Supabase S3 configuration: {', '.join(missing)}",
            )

        self._client = boto3.client(
            "s3",
            endpoint_url=self._settings.supabase_s3_endpoint,
            region_name=self._settings.supabase_s3_region,
            aws_access_key_id=self._settings.supabase_s3_access_key_id,
            aws_secret_access_key=self._settings.supabase_s3_secret_access_key,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
            ),
        )
        return self._client

    def generate_presigned_put_url(
        self,
        bucket: str,
        key: str,
        content_type: str,
        expires_in: int,
    ) -> str:
        """Create a pre-signed PUT URL for single-request direct upload."""
        client = self._get_client()
        try:
            return client.generate_presigned_url(
                ClientMethod="put_object",
                Params={
                    "Bucket": bucket,
                    "Key": key,
                    "ContentType": content_type,
                },
                ExpiresIn=expires_in,
            )
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to generate pre-signed upload URL: {exc}",
            ) from exc

    def create_multipart_upload(self, bucket: str, key: str, content_type: str) -> str:
        """Start an S3 multipart upload and return its UploadId."""
        client = self._get_client()
        try:
            response = client.create_multipart_upload(
                Bucket=bucket,
                Key=key,
                ContentType=content_type,
            )
            return response["UploadId"]
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to initiate multipart upload: {exc}",
            ) from exc

    def generate_presigned_part_urls(
        self,
        bucket: str,
        key: str,
        upload_id: str,
        num_parts: int,
        expires_in: int,
    ) -> list[UploadPartURL]:
        """Generate pre-signed UploadPart URLs for parts 1..num_parts."""
        client = self._get_client()
        parts: list[UploadPartURL] = []
        try:
            for part_number in range(1, num_parts + 1):
                url = client.generate_presigned_url(
                    ClientMethod="upload_part",
                    Params={
                        "Bucket": bucket,
                        "Key": key,
                        "UploadId": upload_id,
                        "PartNumber": part_number,
                    },
                    ExpiresIn=expires_in,
                )
                parts.append(UploadPartURL(part_number=part_number, presigned_url=url))
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to generate pre-signed part URLs: {exc}",
            ) from exc
        return parts

    def complete_multipart_upload(
        self,
        bucket: str,
        key: str,
        upload_id: str,
        parts: list[CompletedPart],
    ) -> None:
        """Assemble uploaded parts in S3."""
        client = self._get_client()
        sorted_parts = sorted(parts, key=lambda item: item.part_number)
        try:
            client.complete_multipart_upload(
                Bucket=bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={
                    "Parts": [
                        {"PartNumber": part.part_number, "ETag": part.etag}
                        for part in sorted_parts
                    ]
                },
            )
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to complete multipart upload: {exc}",
            ) from exc

    def abort_multipart_upload(self, bucket: str, key: str, upload_id: str) -> None:
        """Abort an in-progress multipart upload in S3."""
        client = self._get_client()
        try:
            client.abort_multipart_upload(
                Bucket=bucket,
                Key=key,
                UploadId=upload_id,
            )
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to abort multipart upload: {exc}",
            ) from exc

    def head_object(self, bucket: str, key: str) -> dict[str, Any]:
        """Fetch object metadata from S3 to verify upload completion and size."""
        client = self._get_client()
        try:
            return client.head_object(Bucket=bucket, Key=key)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Uploaded object not found in storage.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to verify uploaded object: {exc}",
            ) from exc
        except BotoCoreError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to verify uploaded object: {exc}",
            ) from exc

    def get_object_bytes(self, bucket: str, key: str) -> bytes:
        """Download raw object bytes from S3."""
        client = self._get_client()
        try:
            response = client.get_object(Bucket=bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Transcript object not found in storage.",
                ) from exc
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to download transcript: {exc}",
            ) from exc
        except BotoCoreError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to download transcript: {exc}",
            ) from exc

    def find_latest_object_key(
        self,
        bucket: str,
        prefix: str,
        suffix: str = "/transcript.json",
    ) -> str | None:
        """Return the most recently modified object key matching prefix and suffix."""
        client = self._get_client()
        try:
            paginator = client.get_paginator("list_objects_v2")
            matches: list[dict[str, Any]] = []
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                for obj in page.get("Contents", []):
                    key = obj.get("Key", "")
                    if key.endswith(suffix) or key == suffix.lstrip("/"):
                        matches.append(obj)
            if not matches:
                return None
            latest = max(matches, key=lambda obj: obj.get("LastModified") or "")
            return latest.get("Key")
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Failed to list transcript objects: {exc}",
            ) from exc


@lru_cache(maxsize=1)
def get_s3_client() -> SupabaseS3Client:
    """Return a cached SupabaseS3Client instance."""
    return SupabaseS3Client(settings)
