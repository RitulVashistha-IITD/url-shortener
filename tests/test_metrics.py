def test_metrics_endpoint_exposes_series(client):
    client.post("/urls", json={"url": "https://example.com"})
    client.get("/1", follow_redirects=False)
    body = client.get("/metrics").text
    assert 'route="/{code}"' in body
    assert 'status="307"' in body
    assert "shortener_cache_lookups_total" in body


def test_route_labels_do_not_leak_raw_paths(client):
    client.get("/zzzz", follow_redirects=False)
    client.get("/no/such/path/here")
    body = client.get("/metrics").text
    assert 'route="/zzzz"' not in body
    assert 'route="unmatched"' in body