def make(client, url="https://example.com/some/long/path"):
    r = client.post("/urls", json={"url": url})
    assert r.status_code == 201
    return r.json()["code"]


def test_create_returns_code(client):
    r = client.post("/urls", json={"url": "https://example.com"})
    assert r.status_code == 201
    assert r.json()["code"] == "1"  # first row has id 1


def test_invalid_url_rejected(client):
    assert client.post("/urls", json={"url": "not a url"}).status_code == 422


def test_redirect(client):
    code = make(client)
    r = client.get(f"/{code}", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "https://example.com/some/long/path"


def test_unknown_code_404(client):
    assert client.get("/zzzz", follow_redirects=False).status_code == 404


def test_malformed_codes_404(client):
    make(client)
    for bad in ["not_valid", "a" * 30, "01"]:
        assert client.get(f"/{bad}", follow_redirects=False).status_code == 404


def test_click_counts(client):
    code = make(client)
    for _ in range(3):
        client.get(f"/{code}", follow_redirects=False)
    assert client.get(f"/urls/{code}/stats").json()["clicks"] == 3