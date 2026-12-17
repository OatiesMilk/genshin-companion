from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

# Isolate offline pytest runs from any local developer .env containing live HoYoLAB cookies
Settings.model_config["env_file"] = None


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        MOCK_MODE=True,
        DATABASE_PATH=str(tmp_path / "test_companion.db"),
        HOYOLAB_CACHE_TTL_SECONDS=300,
    )


@pytest.fixture()
def client(test_settings: Settings) -> Iterator[TestClient]:
    app = create_app(test_settings)
    with TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers={"X-Genshin-Companion-Action": "api"},
    ) as test_client:
        yield test_client
