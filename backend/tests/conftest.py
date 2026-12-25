from pathlib import Path

import pytest

from app.core.config import settings
from app.db.database import initialize_database


@pytest.fixture
def test_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "database_path", tmp_path / "test.sqlite3")
    monkeypatch.setattr(settings, "archive_dir", tmp_path / "archives")
    monkeypatch.setattr(settings, "jwt_secret", "test-only-secret")
    initialize_database()
