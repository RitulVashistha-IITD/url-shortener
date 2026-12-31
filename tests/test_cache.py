from sqlalchemy import text

from app import base62, cache
from app.db import engine


def make(client, url="https://example.com/some/long/path"):
    r = client.post("/urls", json={"url": url})
    assert r.status_code == 201
    return r.json()["code"]


def db_clicks(code):
    """Clicks stored in Postgres only (ignores what's pending in Redis)."""
    with engine.connect() as conn:
        return conn.execute(
            text("select clicks from urls where id = :i"), {"i": base62.decode(code)}
        ).scalar_one()


def test_first_redirect_fills_cache(client):
    code = make(client)
    assert cache.get_url(code) is None
    client.get(f"/{code}", follow_redirects=False)
    assert cache.get_url(code) == "https://example.com/some/long/path"


def test_cache_hits_counted_in_redis_then_flushed(client):
    code = make(client)
    for _ in range(3):
        client.get(f"/{code}", follow_redirects=False)
    assert db_clicks(code) == 1  # only the miss reached Postgres
    assert client.get(f"/urls/{code}/stats").json()["clicks"] == 3  # 1 + 2 pending
    assert cache.flush_clicks() == 2
    assert db_clicks(code) == 3
    assert client.get(f"/urls/{code}/stats").json()["clicks"] == 3


def test_redirect_works_when_redis_is_down(client, monkeypatch):
    code = make(client)
    dead = cache.make_client("redis://localhost:1/0")  # nothing listens on port 1
    monkeypatch.setattr(cache, "r", dead)
    r = client.get(f"/{code}", follow_redirects=False)
    assert r.status_code == 307
    assert client.get(f"/urls/{code}/stats").json()["clicks"] == 1

def test_cache_can_be_disabled(client, monkeypatch):
    code = make(client)
    monkeypatch.setattr(cache, "CACHE_ENABLED", False)
    for _ in range(3):
        client.get(f"/{code}", follow_redirects=False)
    assert cache.r.get(f"url:{code}") is None  # nothing was cached
    assert db_clicks(code) == 3  # every click went to Postgres