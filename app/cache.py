import os

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import update

from app import base62
from app.db import SessionLocal
from app.models import Url

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CACHE_TTL = 3600  # seconds
# Set CACHE_ENABLED=false to run the app without the cache (used for benchmarking)
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "true").lower() != "false"


def make_client(url: str) -> redis.Redis:
    # Short timeouts and zero retries: if Redis is down we fail fast and
    # fall back to Postgres, instead of stalling the request.
    return redis.Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
        retry=Retry(NoBackoff(), 0),
    )


r = make_client(REDIS_URL)


def get_url(code: str) -> str | None:
    if not CACHE_ENABLED:
        return None
    try:
        return r.get(f"url:{code}")
    except redis.RedisError:
        return None  # treat a Redis failure as a cache miss


def set_url(code: str, url: str) -> None:
    if not CACHE_ENABLED:
        return
    try:
        r.set(f"url:{code}", url, ex=CACHE_TTL)
    except redis.RedisError:
        pass


def incr_clicks(code: str) -> None:
    if not CACHE_ENABLED:
        return
    try:
        r.incr(f"clicks:{code}")
    except redis.RedisError:
        pass


def pending_clicks(code: str) -> int:
    try:
        return int(r.get(f"clicks:{code}") or 0)
    except redis.RedisError:
        return 0


def flush_clicks() -> int:
    """Move click counters from Redis into Postgres. Returns clicks moved."""
    pending: dict[str, int] = {}
    try:
        for key in r.scan_iter("clicks:*"):
            n = r.getdel(key)  # atomic read-and-delete, so no click is counted twice
            if n:
                pending[key.removeprefix("clicks:")] = int(n)
    except redis.RedisError:
        pass
    if not pending:
        return 0
    try:
        with SessionLocal() as db:
            for code, n in pending.items():
                db.execute(
                    update(Url)
                    .where(Url.id == base62.decode(code))
                    .values(clicks=Url.clicks + n)
                )
            db.commit()
    except Exception:
        for code, n in pending.items():  # put the counts back so nothing is lost
            try:
                r.incrby(f"clicks:{code}", n)
            except redis.RedisError:
                pass
        raise
    return sum(pending.values())