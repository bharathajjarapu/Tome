"""Uploaded files on the local filesystem. Swap this module to store them elsewhere."""

import hashlib
import re
import uuid
from pathlib import Path
from typing import BinaryIO

from tome.core.config import settings

SUFFIX = re.compile(r"^\.[A-Za-z0-9]{1,10}$")
BLOCK = 1024 * 1024


class TooLarge(Exception):
    """The upload exceeded the configured byte limit."""


def path(key: str) -> Path:
    return settings.upload_dir / key


def save(source: BinaryIO, filename: str) -> tuple[str, str]:
    """Copy and hash an upload in bounded blocks under a generated key."""
    suffix = Path(filename).suffix.lower()
    key = uuid.uuid4().hex + (suffix if SUFFIX.match(suffix) else "")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    remaining = settings.max_upload_bytes
    try:
        with path(key).open("wb") as target:
            while block := source.read(min(BLOCK, remaining + 1)):
                remaining -= len(block)
                if remaining < 0:
                    raise TooLarge
                digest.update(block)
                target.write(block)
    except Exception:
        delete(key)
        raise
    return key, digest.hexdigest()


def open(key: str) -> bytes:
    return path(key).read_bytes()


def delete(key: str) -> None:
    path(key).unlink(missing_ok=True)
