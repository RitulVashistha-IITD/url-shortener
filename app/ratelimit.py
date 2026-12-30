import os

import redis
from fastapi import HTTPException, Request

from app import cache, metrics

CAPACITY = int(os.getenv("RATE_LIMIT_CAPACITY", "10"))  # max burst
REFILL_PER_SEC = float(os.getenv("RATE_LIMIT_REFILL_PER_SEC", "1"))  # sustained rate

# Runs *inside* Redis as one atomic step, so two simultaneous requests
# can never both read the same token count and both get through.
TOKEN_BUCKET_LUA = """
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000

local data = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil then
  tokens = capacity
  ts = now
end

tokens = math.min(capacity, tokens + math.max(0, now - ts) * rate)

local allowed = 0
local retry_after = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
else
  retry_after = math.ceil((1 - tokens) / rate)
end

redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', KEYS[1], math.ceil(capacity / rate) + 1)
return {allowed, retry_after}
"""


def take_token(key: str, capacity: float, refill_per_sec: float) -> tuple[bool, int]:
    """Try to take one token. Returns (allowed, seconds_to_wait)."""
    try:
        allowed, retry_after = cache.r.eval(
            TOKEN_BUCKET_LUA, 1, f"rl:{key}", capacity, refill_per_sec
        )
        return bool(allowed), int(retry_after)
    except redis.RedisError:
        return True, 0  # fail open: a Redis outage must not block creating links


def rate_limit_create(request: Request):
    ip = request.client.host if request.client else "unknown"
    allowed, retry_after = take_token(f"create:{ip}", CAPACITY, REFILL_PER_SEC)
    if not allowed:
        metrics.RATE_LIMITED.inc()
        raise HTTPException(
            status_code=429,
            detail="Too many requests",
            headers={"Retry-After": str(retry_after)},
        )