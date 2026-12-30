import asyncio
import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, HttpUrl
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import base62, cache, metrics
from app.db import Base, SessionLocal, engine
from app.models import Url
from app.ratelimit import rate_limit_create

MAX_CODE_LEN = 10  # 62**10 still fits in a Postgres BIGINT
FLUSH_INTERVAL = 5  # seconds between click syncs to Postgres

log = logging.getLogger("shortener")


async def flush_loop():
    while True:
        await asyncio.sleep(FLUSH_INTERVAL)
        try:
            await asyncio.to_thread(cache.flush_clicks)
        except Exception:
            log.exception("click flush failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # create tables on startup
    task = asyncio.create_task(flush_loop())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    try:
        await asyncio.to_thread(cache.flush_clicks)  # final sync on shutdown
    except Exception:
        log.exception("final click flush failed")


app = FastAPI(title="URL Shortener", lifespan=lifespan)


def get_db():
    with SessionLocal() as db:
        yield db


class CreateRequest(BaseModel):
    url: HttpUrl


def code_to_id(code: str) -> int:
    """Turn a short code into a row ID, or 404 if it can't be valid."""
    not_found = HTTPException(status_code=404, detail="Not found")
    if len(code) > MAX_CODE_LEN:
        raise not_found
    try:
        url_id = base62.decode(code)
    except ValueError:
        raise not_found
    if base62.encode(url_id) != code:  # rejects "01" as an alias of "1"
        raise not_found
    return url_id


def url_payload(row: Url) -> dict:
    code = base62.encode(row.id)
    return {"code": code, "short_url": f"/{code}", "original_url": row.original_url}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.middleware("http")
async def track_metrics(request: Request, call_next):
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        path = route.path if route else "unmatched"
        if path != "/metrics":
            metrics.HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            metrics.HTTP_LATENCY.labels(path).observe(time.perf_counter() - start)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/urls", status_code=201, dependencies=[Depends(rate_limit_create)])
def create_url(
    body: CreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, max_length=255),
    db: Session = Depends(get_db),
):
    original = str(body.url)
    key = idempotency_key or None  # treat an empty header as "no key"

    def replay(row: Url) -> dict:
        if row.original_url != original:
            raise HTTPException(
                status_code=422,
                detail="Idempotency-Key was already used with a different URL",
            )
        response.status_code = 200  # 200 = "already created", 201 = "created now"
        return url_payload(row)

    if key:
        existing = db.scalar(select(Url).where(Url.idempotency_key == key))
        if existing:
            return replay(existing)

    row = Url(original_url=original, idempotency_key=key)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # Two requests with the same key arrived at the same instant and
        # the other one won. Fetch its row and replay it.
        db.rollback()
        if not key:
            raise
        existing = db.scalar(select(Url).where(Url.idempotency_key == key))
        if existing is None:
            raise
        return replay(existing)
    return url_payload(row)


@app.get("/urls/{code}/stats")
def stats(code: str, db: Session = Depends(get_db)):
    row = db.get(Url, code_to_id(code))
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "code": code,
        "original_url": row.original_url,
        "clicks": row.clicks + cache.pending_clicks(code),  # Postgres + not-yet-synced
        "created_at": row.created_at,
    }


@app.get("/{code}")
def redirect(code: str, db: Session = Depends(get_db)):
    code_to_id(code)  # validate first, so garbage codes never reach Redis

    cached = cache.get_url(code)
    if cached:  # cache hit: no database work at all
        metrics.CACHE_LOOKUPS.labels("hit").inc()
        cache.incr_clicks(code)
        return RedirectResponse(cached, status_code=307)

    metrics.CACHE_LOOKUPS.labels("miss").inc()
    # cache miss: read Postgres (and count the click there), then fill the cache
    original = db.execute(
        update(Url)
        .where(Url.id == code_to_id(code))
        .values(clicks=Url.clicks + 1)
        .returning(Url.original_url)
    ).scalar_one_or_none()
    if original is None:
        raise HTTPException(status_code=404, detail="Not found")
    db.commit()
    cache.set_url(code, original)
    return RedirectResponse(original, status_code=307)