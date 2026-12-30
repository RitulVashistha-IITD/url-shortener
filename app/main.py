import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, HttpUrl
from sqlalchemy import update
from sqlalchemy.orm import Session

from app import base62, cache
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


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/urls", status_code=201, dependencies=[Depends(rate_limit_create)])
def create_url(body: CreateRequest, db: Session = Depends(get_db)):
    row = Url(original_url=str(body.url))
    db.add(row)
    db.commit()
    code = base62.encode(row.id)
    return {"code": code, "short_url": f"/{code}", "original_url": row.original_url}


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
        cache.incr_clicks(code)
        return RedirectResponse(cached, status_code=307)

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