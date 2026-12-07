"""Upload validation: file type is checked from the file's leading bytes, not only its name."""

import hashlib
from pathlib import PurePath
from typing import BinaryIO

ALLOWED = {
    # extension: (magic prefix, canonical content type)
    ".pdf": (b"%PDF-", "application/pdf"),
    ".png": (b"\x89PNG\r\n\x1a\n", "image/png"),
    ".jpg": (b"\xff\xd8\xff", "image/jpeg"),
    ".jpeg": (b"\xff\xd8\xff", "image/jpeg"),
    ".xlsx": (b"PK\x03\x04", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ".docx": (b"PK\x03\x04", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
}


class FileRejected(ValueError):
    pass


def safe_file_name(name: str) -> str:
    base = PurePath(name.replace("\\", "/")).name.strip()
    cleaned = "".join(c for c in base if c.isalnum() or c in " ._-()").strip()
    if not cleaned or cleaned.startswith("."):
        raise FileRejected("Invalid file name")
    return cleaned[:200]


def detect_type(file_name: str, head: bytes) -> str:
    ext = PurePath(file_name).suffix.lower()
    if ext not in ALLOWED:
        raise FileRejected(f"Unsupported file type {ext or '(none)'}; allowed: {', '.join(sorted(ALLOWED))}")
    magic, content_type = ALLOWED[ext]
    if not head.startswith(magic):
        raise FileRejected("File content does not match its extension")
    return content_type


def checksum_and_size(fileobj: BinaryIO, max_bytes: int) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    fileobj.seek(0)
    while chunk := fileobj.read(1024 * 1024):
        size += len(chunk)
        if size > max_bytes:
            raise FileRejected(f"File exceeds the {max_bytes // (1024 * 1024)} MB limit")
        digest.update(chunk)
    fileobj.seek(0)
    if size == 0:
        raise FileRejected("File is empty")
    return digest.hexdigest(), size
