def test_whoami_ip_reflects_only_the_callers_own_request(client):
    r = client.get("/api/meta/whoami-ip", headers={"X-Forwarded-For": "203.0.113.9"})
    assert r.status_code == 200
    body = r.get_json()
    assert set(body) == {"seen_as", "socket_peer", "x_forwarded_for", "headers"}
    assert body["x_forwarded_for"] == ["203.0.113.9"]
