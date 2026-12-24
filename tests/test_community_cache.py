"""Community answers are kept for a minute per area and day, and never handed to a viewer of another area."""
from conftest import make_app, post, sign_in, signed_place
from test_community import make_bees

from app import cache

AUSTIN = {"latitude": 30.27, "longitude": -97.74, "place_name": "Austin", "region": "Texas",
          "country_code": "US", "country_name": "United States"}
DENVER = {"latitude": 39.74, "longitude": -104.99, "place_name": "Denver", "region": "Colorado",
          "country_code": "US", "country_name": "United States"}
LONDON = {"latitude": 51.51, "longitude": -0.13, "place_name": "London", "region": "England",
          "country_code": "GB", "country_name": "United Kingdom"}


def viewer(app, email, location):
    client = app.test_client()
    sign_in(client, email)
    assert post(client, "/api/me", {"location": signed_place(client, location)}, method="PATCH").status_code == 200
    return client


def areas(client, days=30):
    r = client.get(f"/api/community?days={days}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["areas"]


def test_cached_per_area_never_across_areas(tmp_path):
    app = make_app(tmp_path, PUBLIC_CACHE_SECONDS=60)
    make_bees(app, 5, mood=5)                                         # Texas
    make_bees(app, 5, region="Colorado", mood=1)                      # Colorado
    make_bees(app, 5, region="England", code="GB", country="United Kingdom", mood=3)
    texan = viewer(app, "tex@example.com", AUSTIN)
    first = areas(texan)
    assert first["local"]["name"] == "Texas" and first["local"]["today"]["today"]["average"] == 5

    # Others in other areas get their own local and country figures, not the Texan's.
    colorado = areas(viewer(app, "col@example.com", DENVER))
    assert colorado["local"]["name"] == "Colorado" and colorado["local"]["today"]["today"]["average"] == 1
    london = areas(viewer(app, "lon@example.com", LONDON))
    assert london["country"]["name"] == "United Kingdom" and london["local"]["name"] == "England"
    assert london["country"]["bees"] == 5 and first["country"]["bees"] == 10

    # New check-ins show after the minute is up; until then everyone in Texas gets the kept answer.
    make_bees(app, 5, mood=1, prefix="late")
    assert areas(viewer(app, "tex2@example.com", AUSTIN))["local"] == first["local"]
    with app.app_context():
        cache.clear_all()
    assert areas(texan)["local"]["today"]["today"]["average"] == 3

    # Each range is its own answer.
    assert areas(texan, days=7)["local"]["range"]["days"] == 7


def test_lru_keeps_a_few_hundred_answers():
    store = cache.TTLCache(seconds=60, max_entries=3)
    for key in "abcd":
        assert store.get_or_build(key, lambda k=key: k.upper()) == key.upper()
    assert len(store) == 3
    calls = []
    store.get_or_build("a", lambda: calls.append(1) or "again")
    assert calls == [1]                                               # "a" was the oldest, so it went
    assert store.get_or_build("d", lambda: "not used") == "D"
