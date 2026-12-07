"""Object storage for original source files and generated reports.

Original uploads are write-once: put() refuses to overwrite an existing key.
"local" is for development; "supabase" uses a private Supabase Storage bucket with the
service-role key, which never leaves the backend.
"""

import shutil
from pathlib import Path
from typing import BinaryIO, Protocol

import httpx

from app.config import get_settings


class StorageError(RuntimeError):
    pass


class Storage(Protocol):
    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None: ...
    def open_local_path(self, key: str) -> Path: ...
    def exists(self, key: str) -> bool: ...


def _safe_key(key: str) -> str:
    parts = key.split("/")
    if key.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise StorageError(f"Invalid storage key: {key!r}")
    return key


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / _safe_key(key)).resolve()
        if not path.is_relative_to(self.root):
            raise StorageError("Key escapes storage root")
        return path

    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None:
        path = self._path(key)
        if path.exists():
            raise StorageError("Object already exists; originals are never overwritten")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "xb") as out:
            shutil.copyfileobj(fileobj, out, length=1024 * 1024)

    def open_local_path(self, key: str) -> Path:
        path = self._path(key)
        if not path.exists():
            raise StorageError("Object not found")
        return path

    def exists(self, key: str) -> bool:
        return self._path(key).exists()


class SupabaseStorage:
    """Supabase Storage via its REST API. Downloads are cached on local disk for parsing."""

    def __init__(self, url: str, service_key: str, bucket: str, cache_dir: Path) -> None:
        if not url or not service_key:
            raise StorageError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required")
        self.base = url.rstrip("/") + "/storage/v1/object"
        self.bucket = bucket
        self.headers = {"Authorization": f"Bearer {service_key}", "apikey": service_key}
        self.cache = cache_dir
        self.cache.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None:
        headers = {**self.headers, "Content-Type": content_type, "x-upsert": "false"}
        with httpx.Client(timeout=120) as client:
            r = client.post(f"{self.base}/{self.bucket}/{_safe_key(key)}", headers=headers, content=fileobj.read())
        if r.status_code >= 300:
            raise StorageError(f"Supabase upload failed ({r.status_code})")

    def open_local_path(self, key: str) -> Path:
        path = (self.cache / _safe_key(key)).resolve()
        if path.exists():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        with httpx.Client(timeout=120) as client, client.stream(
            "GET", f"{self.base}/authenticated/{self.bucket}/{key}", headers=self.headers
        ) as r:
            if r.status_code >= 300:
                raise StorageError(f"Supabase download failed ({r.status_code})")
            with open(tmp, "wb") as out:
                for chunk in r.iter_bytes(1024 * 1024):
                    out.write(chunk)
        tmp.replace(path)
        return path

    def exists(self, key: str) -> bool:
        with httpx.Client(timeout=30) as client:
            r = client.head(f"{self.base}/authenticated/{self.bucket}/{_safe_key(key)}", headers=self.headers)
        return r.status_code == 200


class SupabaseS3Storage:
    """Supabase Storage through its S3-compatible API (access keys scoped to Storage only).

    The bucket must be private. Downloads are cached on local disk because the parser
    needs a seekable file; Render's disk is temporary, so the cache simply refills.
    """

    def __init__(self, endpoint: str, region: str, key_id: str, secret: str, bucket: str, cache_dir: Path) -> None:
        if not (endpoint and region and key_id and secret):
            raise StorageError("SUPABASE_S3_ENDPOINT, _REGION, _ACCESS_KEY_ID and _SECRET_ACCESS_KEY are required")
        import boto3
        from botocore.config import Config

        self.client = boto3.client(
            "s3", endpoint_url=endpoint.rstrip("/"), region_name=region,
            aws_access_key_id=key_id, aws_secret_access_key=secret,
            config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3, "mode": "standard"},
                          connect_timeout=15, read_timeout=120),
        )
        self.bucket = bucket
        self.cache = cache_dir
        self.cache.mkdir(parents=True, exist_ok=True)
        self._bucket_checked = False

    def _ensure_bucket(self) -> None:
        if self._bucket_checked:
            return
        from botocore.exceptions import ClientError

        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code not in ("404", "NoSuchBucket", "NotFound"):
                raise StorageError(f"Cannot access bucket {self.bucket!r}: {code or exc}")
            self.client.create_bucket(Bucket=self.bucket)  # Supabase creates S3-API buckets as private
        self._bucket_checked = True

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        self._ensure_bucket()
        try:
            self.client.head_object(Bucket=self.bucket, Key=_safe_key(key))
            return True
        except ClientError as exc:
            if str(exc.response.get("Error", {}).get("Code", "")) in ("404", "NoSuchKey", "NotFound"):
                return False
            raise StorageError(f"Storage check failed: {exc}")

    def put(self, key: str, fileobj: BinaryIO, content_type: str) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        if self.exists(key):
            raise StorageError("Object already exists; originals are never overwritten")
        try:
            self.client.upload_fileobj(fileobj, self.bucket, _safe_key(key), ExtraArgs={"ContentType": content_type})
        except (BotoCoreError, ClientError) as exc:
            raise StorageError(f"Supabase upload failed: {exc}")

    def open_local_path(self, key: str) -> Path:
        from botocore.exceptions import BotoCoreError, ClientError

        path = (self.cache / _safe_key(key)).resolve()
        if path.exists():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            self.client.download_file(self.bucket, key, str(tmp))
        except (BotoCoreError, ClientError) as exc:
            tmp.unlink(missing_ok=True)
            raise StorageError(f"Supabase download failed: {exc}")
        tmp.replace(path)
        return path


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        cache = s.local_storage_dir / "_cache"
        if s.storage_backend == "supabase" and s.supabase_s3_access_key_id:
            _storage = SupabaseS3Storage(s.supabase_s3_endpoint, s.supabase_s3_region, s.supabase_s3_access_key_id,
                                         s.supabase_s3_secret_access_key, s.supabase_bucket, cache)
        elif s.storage_backend == "supabase":
            _storage = SupabaseStorage(s.supabase_url, s.supabase_service_role_key, s.supabase_bucket, cache)
        else:
            _storage = LocalStorage(s.local_storage_dir)
    return _storage
