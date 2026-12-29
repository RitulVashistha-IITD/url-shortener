from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, HttpUrl
from sqlalchemy import update
from sqlalchemy.orm import Session

from app import base62
from app.db import Base, SessionLocal, engine
from app.models import Url

MAX_CODE_LEN = 10  # 62**10 still fits in a Postgres BIGINT


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # create tables on startup
    yield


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


@app.post("/urls", status_code=201)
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
        "clicks": row.clicks,
        "created_at": row.created_at,
    }


@app.get("/{code}")
def redirect(code: str, db: Session = Depends(get_db)):
    url_id = code_to_id(code)
    original = db.execute(
        update(Url)
        .where(Url.id == url_id)
        .values(clicks=Url.clicks + 1)
        .returning(Url.original_url)
    ).scalar_one_or_none()
    if original is None:
        raise HTTPException(status_code=404, detail="Not found")
    db.commit()
    return RedirectResponse(original, status_code=307)