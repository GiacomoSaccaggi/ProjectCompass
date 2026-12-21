# +----------------------------------------------+
# | ARTIFACT STORE                               |
# +----------------------------------------------+
"""Pluggable artifact storage backends — S3/MinIO or local filesystem."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import shutil
from abc import ABC, abstractmethod
from typing import Any

from logging_config import logger


class ArtifactBackend(ABC):
    """Abstract storage backend for artifacts and cached datasets."""

    @abstractmethod
    def put(self, key: str, data: bytes) -> str:
        """Store raw bytes, return the storage path/key."""

    @abstractmethod
    def put_file(self, key: str, local_path: str) -> str:
        """Store a local file, return the storage path/key."""

    @abstractmethod
    def get(self, key: str) -> bytes:
        """Retrieve raw bytes by key."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Remove an artifact by key."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Check if a key exists."""

    @abstractmethod
    def url(self, key: str) -> str | None:
        """Return a download URL if available, else None."""


class LocalArtifactBackend(ArtifactBackend):
    """Store artifacts on the local filesystem."""

    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        os.makedirs(base_dir, exist_ok=True)

    def _path(self, key: str) -> str:
        safe = key.replace("..", "").lstrip("/")
        return os.path.join(self.base_dir, safe)

    def put(self, key: str, data: bytes) -> str:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def put_file(self, key: str, local_path: str) -> str:
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy2(local_path, path)
        return path

    def get(self, key: str) -> bytes:
        with open(self._path(key), "rb") as f:
            return f.read()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if os.path.exists(path):
            os.remove(path)

    def exists(self, key: str) -> bool:
        return os.path.exists(self._path(key))

    def url(self, key: str) -> str | None:
        return None


class S3ArtifactBackend(ArtifactBackend):
    """Store artifacts in S3/MinIO."""

    def __init__(
        self,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str = "pc-artifacts",
        region: str = "us-east-1",
    ):
        import boto3
        from botocore.config import Config as BotoConfig

        self.bucket = bucket
        self._s3 = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=BotoConfig(signature_version="s3v4"),
            region_name=region,
        )
        try:
            self._s3.head_bucket(Bucket=bucket)
        except Exception:
            try:
                self._s3.create_bucket(Bucket=bucket)
            except Exception:
                pass

    def put(self, key: str, data: bytes) -> str:
        self._s3.put_object(Bucket=self.bucket, Key=key, Body=data)
        return f"s3://{self.bucket}/{key}"

    def put_file(self, key: str, local_path: str) -> str:
        self._s3.upload_file(local_path, self.bucket, key)
        return f"s3://{self.bucket}/{key}"

    def get(self, key: str) -> bytes:
        resp = self._s3.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    def delete(self, key: str) -> None:
        self._s3.delete_object(Bucket=self.bucket, Key=key)

    def exists(self, key: str) -> bool:
        try:
            self._s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def url(self, key: str) -> str | None:
        try:
            return self._s3.generate_presigned_url(
                "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=3600,
            )
        except Exception:
            return None


def create_backend(app_config: dict[str, Any] | None = None) -> ArtifactBackend:
    """Factory: create the configured artifact backend from env vars or app config."""
    endpoint = os.environ.get("PC_S3_ENDPOINT", "").strip()
    access_key = os.environ.get("PC_S3_ACCESS_KEY", "").strip()
    secret_key = os.environ.get("PC_S3_SECRET_KEY", "").strip()
    bucket = os.environ.get("PC_S3_BUCKET", "pc-artifacts").strip()

    if endpoint and access_key:
        logger.info("Artifact store: S3 (%s/%s)", endpoint, bucket)
        return S3ArtifactBackend(endpoint, access_key, secret_key, bucket)

    data_dir = os.environ.get("DATA_DIR", ".")
    if app_config:
        data_dir = str(app_config.get("DATA_DIR", data_dir))
    base = os.path.join(data_dir, "artifacts")
    logger.info("Artifact store: local (%s)", base)
    return LocalArtifactBackend(base)


def file_checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def guess_content_type(filename: str) -> str:
    ct, _ = mimetypes.guess_type(filename)
    return ct or "application/octet-stream"
