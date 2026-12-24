"""Groundwork shared by Community, What's buzzing and the dashboard: community areas and simulated users."""
from conftest import post, sign_in


def test_area_keeps_region_and_country(client):
    sign_in(client)
    r = post(client, "/api/me", {"location": {"latitude": 30.2672, "longitude": -97.7431, "place_name": "Austin",
                                              "region": "Texas", "country_code": "us",
                                              "country_name": "United States"}}, method="PATCH")
    assert r.status_code == 200, r.get_json()
    loc = r.get_json()["user"]["location"]
    assert loc == {"latitude": 30.27, "longitude": -97.74, "place_name": "Austin", "region": "Texas",
                   "country_code": "US", "country_name": "United States"}
    r = post(client, "/api/me", {"location": None}, method="PATCH")
    assert r.get_json()["user"]["location"] is None


def test_area_rejects_bad_country_code(client):
    sign_in(client)
    r = post(client, "/api/me", {"location": {"latitude": 1, "longitude": 2, "country_code": "USA"}},
             method="PATCH")
    assert r.status_code == 400



def test_animations_setting(client):
    user = sign_in(client)
    assert user["animations_off"] is False
    r = post(client, "/api/me", {"animations_off": True}, method="PATCH")
    assert r.status_code == 200 and r.get_json()["user"]["animations_off"] is True
    assert client.get("/api/me").get_json()["user"]["animations_off"] is True
    for bad in ("yes", 1, None):
        assert post(client, "/api/me", {"animations_off": bad}, method="PATCH").status_code == 400
