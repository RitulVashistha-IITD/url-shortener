import time

from app import cache, ratelimit


def create(client):
    return client.post("/urls", json={"url": "https://example.com"})


def test_burst_then_429(client):
    for _ in range(ratelimit.CAPACITY):
        assert create(client).status_code == 201
    r = create(client)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


def test_tokens_refill():
    # 1-token bucket that refills at 20 tokens/sec (one every 50 ms)
    assert ratelimit.take_token("t", 1, 20)[0] is True
    assert ratelimit.take_token("t", 1, 20)[0] is False
    time.sleep(0.1)
    assert ratelimit.take_token("t", 1, 20)[0] is True


def test_buckets_are_per_key():
    assert ratelimit.take_token("alice", 1, 0.001)[0] is True
    assert ratelimit.take_token("alice", 1, 0.001)[0] is False
    assert ratelimit.take_token("bob", 1, 0.001)[0] is True  # bob is unaffected


def test_fails_open_when_redis_is_down(client, monkeypatch):
    monkeypatch.setattr(cache, "r", cache.make_client("redis://localhost:1/0"))
    for _ in range(ratelimit.CAPACITY + 3):
        assert create(client).status_code == 201