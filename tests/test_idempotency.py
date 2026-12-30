def post(client, url="https://example.com", key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post("/urls", json={"url": url}, headers=headers)


def test_same_key_returns_same_link(client):
    a = post(client, key="abc")
    b = post(client, key="abc")
    assert a.status_code == 201
    assert b.status_code == 200
    assert a.json()["code"] == b.json()["code"]


def test_replay_creates_no_extra_row(client):
    post(client, key="abc")
    post(client, key="abc")
    assert post(client).json()["code"] == "2"  # only one row existed before this


def test_no_key_creates_new_link_each_time(client):
    assert post(client).json()["code"] != post(client).json()["code"]


def test_different_keys_create_different_links(client):
    assert post(client, key="a").json()["code"] != post(client, key="b").json()["code"]


def test_same_key_different_url_rejected(client):
    post(client, url="https://a.example.com", key="k")
    r = post(client, url="https://b.example.com", key="k")
    assert r.status_code == 422