"""Object storage (spec 5): local disk by default; S3 / MinIO when STORAGE_BACKEND=s3|minio (S3_BUCKET then required).
PDF parsing needs a file path, so S3 objects are cached locally by key (keys are content hashes,
so a cached copy never goes stale)."""
from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from app.config import get_settings

log = logging.getLogger("storage")


class LocalStorage:
    name = "local"

    def __init__(self, root: Path):
        self.root = root

    def put(self, key: str, data: bytes) -> None:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def path(self, key: str) -> Path:
        return self.root / key

    def health(self) -> str:
        return "ok" if self.root.exists() or self.root.parent.exists() else "missing"


class S3Storage:
    name = "s3"

    def __init__(self, bucket: str):
        import boto3
        self.bucket = bucket
        endpoint = os.getenv("S3_ENDPOINT_URL") or os.getenv("S3_ENDPOINT") or None          # spec name, or the older one
        self.s3 = boto3.client("s3", endpoint_url=endpoint, region_name=os.getenv("S3_REGION", "us-east-1"),
                               aws_access_key_id=os.getenv("S3_ACCESS_KEY") or None, aws_secret_access_key=os.getenv("S3_SECRET_KEY") or None)
        self.cache = Path(os.getenv("S3_CACHE_DIR", str(get_settings().storage_dir.parent / "s3cache")))
        try:
            self.s3.head_bucket(Bucket=bucket)
        except ClientError:  # 404/403 on HEAD: the bucket does not exist yet (any other failure surfaces at startup)
            self.s3.create_bucket(Bucket=bucket)

    def put(self, key: str, data: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data)

    def get(self, key: str) -> bytes:
        data: bytes = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        return data

    def path(self, key: str) -> Path:
        p = self.cache / key
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(self.get(key))
        return p

    def health(self) -> str:
        try:
            self.s3.head_bucket(Bucket=self.bucket)
            return "ok"
        except (BotoCoreError, ClientError) as e:  # endpoint down, bad credentials, missing bucket
            return f"error: {type(e).__name__}"


OBJECT_BACKENDS = ("s3", "minio")


@lru_cache
def storage() -> S3Storage | LocalStorage:
    """STORAGE_BACKEND decides (default local). S3_* values alone never switch it: a .env copied from the docker-compose
    setup carries S3_BUCKET + http://minio:9000, a host that only exists inside compose, and must not break a deploy."""
    backend = (os.getenv("STORAGE_BACKEND") or get_settings().storage_backend or "local").strip().lower()
    bucket = os.getenv("S3_BUCKET") or get_settings().s3_bucket
    if backend in OBJECT_BACKENDS:
        if not bucket:
            raise RuntimeError(f"STORAGE_BACKEND={backend} needs S3_BUCKET")
        return S3Storage(bucket)
    if bucket:
        log.info("storage: STORAGE_BACKEND=%s, so S3_* settings are ignored (set STORAGE_BACKEND=s3 or minio to use them)", backend)
    return LocalStorage(get_settings().storage_dir)
