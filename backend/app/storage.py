"""File storage in a private Supabase Storage bucket, through its S3 protocol.

Original uploads are write-once: put() refuses to overwrite an existing key.
The parser needs a seekable file, so downloads are cached in the server's temporary folder.
"""

import tempfile
from pathlib import Path
from typing import BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import get_settings


class StorageError(RuntimeError):
    pass


def _safe_key(key: str) -> str:
    parts = key.split("/")
    if key.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise StorageError(f"Invalid storage key: {key!r}")
    return key


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


class SupabaseStorage:
    def __init__(self, endpoint: str, region: str, key_id: str, secret: str, bucket: str) -> None:
        self.client = boto3.client(
            "s3", endpoint_url=endpoint.rstrip("/"), region_name=region,
            aws_access_key_id=key_id, aws_secret_access_key=secret,
            config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3, "mode": "standard"},
                          connect_timeout=15, read_timeout=120),
        )
        self.bucket = bucket
        self.cache = Path(tempfile.gettempdir()) / "offernote-cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self._bucket_checked = False

    def _ensure_bucket(self) -> None:
        if self._bucket_checked:
            return
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if _code(exc) not in ("404", "NoSuchBucket", "NotFound"):
                raise StorageError(f"Cannot access bucket {self.bucket!r}: {_code(exc) or exc}")
            self.client.create_bucket(Bucket=self.bucket)  # buckets created through S3 are private
        self._bucket_checked = True

    def exists(self, key: str) -> bool:
        self._ensure_bucket()
        try:
            self.client.head_object(Bucket=self.bucket, Key=_safe_key(key))
            return True
        except ClientError as exc:
            if _code(exc) in ("404", "NoSuchKey", "NotFound"):
                return False
            raise StorageError(f"Storage check failed: {exc}")

    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None:
        if self.exists(key):
            raise StorageError("Object already exists; originals are never overwritten")
        try:
            self.client.upload_fileobj(fileobj, self.bucket, _safe_key(key), ExtraArgs={"ContentType": content_type})
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(f"Upload failed: {exc}")

    def open_local_path(self, key: str) -> Path:
        path = (self.cache / _safe_key(key)).resolve()
        if path.exists():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            self.client.download_file(self.bucket, key, str(tmp))
        except (BotoCoreError, ClientError) as exc:
            tmp.unlink(missing_ok=True)
            raise StorageError(f"Download failed: {exc}")
        tmp.replace(path)
        return path


_storage: SupabaseStorage | None = None


def get_storage() -> SupabaseStorage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = SupabaseStorage(s.supabase_s3_endpoint, s.supabase_s3_region, s.supabase_s3_access_key_id,
                                   s.supabase_s3_secret_access_key, s.supabase_bucket)
    return _storage
