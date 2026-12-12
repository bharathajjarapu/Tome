import hashlib
from io import BytesIO
from pathlib import Path

import pytest

from tome import storage
from tome.core.config import settings


def test_round_trip() -> None:
    data = b"x" * (storage.BLOCK + 1)
    key, digest = storage.save(BytesIO(data), "notes.pdf")
    assert key.endswith(".pdf")
    assert storage.open(key) == data
    assert digest == hashlib.sha256(data).hexdigest()
    storage.delete(key)
    assert not storage.path(key).exists()


def test_traversal_stays_inside_upload_dir() -> None:
    key, _ = storage.save(BytesIO(b"x"), "../../etc/passwd")
    stored = storage.path(key).resolve()
    assert stored.parent == Path(settings.upload_dir).resolve()
    assert "passwd" not in key


def test_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject oversized streams even without a declared length and clean partial files."""
    monkeypatch.setattr(settings, "max_upload_bytes", storage.BLOCK)
    before = set(settings.upload_dir.iterdir())
    with pytest.raises(storage.TooLarge):
        storage.save(BytesIO(b"x" * (storage.BLOCK + 1)), "notes.pdf")
    assert set(settings.upload_dir.iterdir()) == before


def test_interrupted() -> None:
    """A failed read must remove any blocks already written."""
    class Broken(BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise OSError("connection closed")
            return super().read(size)

    before = set(settings.upload_dir.iterdir())
    with pytest.raises(OSError):
        storage.save(Broken(b"partial"), "file.txt")
    assert set(settings.upload_dir.iterdir()) == before
