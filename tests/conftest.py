import os

# Force test databases *before* the app is imported, so tests can never touch real data.
os.environ["DATABASE_URL"] = (
    "postgresql+psycopg://shortener:shortener@localhost:5432/shortener_test"
)
os.environ["REDIS_URL"] = "redis://localhost:6379/1"  # db 1, separate from dev's db 0

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.models  # noqa: F401  (registers the table)
from app import cache
from app.db import Base, engine
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def _create_tables():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@pytest.fixture(autouse=True)
def _clean_state():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE urls RESTART IDENTITY"))
    cache.r.flushdb()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c