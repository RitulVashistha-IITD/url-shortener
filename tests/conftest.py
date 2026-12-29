import os

# Force the test DB *before* the app is imported, so tests can never wipe real data.
os.environ["DATABASE_URL"] = (
    "postgresql+psycopg://shortener:shortener@localhost:5432/shortener_test"
)

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.models  # noqa: F401  (registers the table)
from app.db import Base, engine
from app.main import app


@pytest.fixture(scope="session", autouse=True)
def _create_tables():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


@pytest.fixture(autouse=True)
def _clean_table():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE urls RESTART IDENTITY"))


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c