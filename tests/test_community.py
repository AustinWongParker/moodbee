"""Community API: area aggregation, the 5-bee floor, public check-ins only, no personal data, events."""
import json
from datetime import timedelta

from conftest import post, sign_in, signed_place

from app.models import CommunityEvent, MoodEntry, User, db
from app.weather import local_today

AUSTIN = {"latitude": 30.27, "longitude": -97.74, "place_name": "Austin", "region": "Texas",
          "country_code": "US", "country_name": "United States"}


def make_bees(app, n, region="Texas", code="US", country="United States", mood=3, days=(0,), public=True,
              bot=False, tz="Europe/London", note="secret note", prefix="bee"):
    """n users in an area, each with one check-in per day offset (0 = today). Returns their emails."""
    emails = []
    with app.app_context():
        for i in range(n):
            email = f"{prefix}{i}-{region.lower().replace(' ', '')}@example.com"
            u = User(email=email, timezone=tz, latitude=30.27, longitude=-97.74, place_name="Secret Street",
                     region=region, country_code=code, country_name=country, is_bot=bot)
            db.session.add(u)
            db.session.flush()
            today = local_today(u)
            for off in days:
                m = mood(off) if callable(mood) else mood
                db.session.add(MoodEntry(user_id=u.id, date=today - timedelta(days=off), slot="morning",
                                         mood=m, note=note, is_public=public))
            emails.append(email)
        db.session.commit()
    return emails


def viewer(client, location=AUSTIN):
    me = sign_in(client)
    if location is not None:
        r = post(client, "/api/me", {"location": signed_place(client, location)}, method="PATCH")
        assert r.status_code == 200, r.get_json()
    return me


def get(client, days=30):
    r = client.get(f"/api/community?days={days}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_needs_sign_in(client):
    assert client.get("/api/community").status_code == 401


def test_bad_range(client):
    viewer(client)
    assert client.get("/api/community?days=12").status_code == 400
    assert client.get("/api/community?days=abc").status_code == 400


def test_three_areas_aggregate(app, client):
    viewer(client)
    make_bees(app, 5, mood=4)
    make_bees(app, 5, region="California", mood=2)
    make_bees(app, 6, region="England", code="GB", country="United Kingdom", mood=5)
    data = get(client)
    local, country, world = data["areas"]["local"], data["areas"]["country"], data["areas"]["global"]
    assert local["name"] == "Texas" and country["name"] == "United States" and world["name"] == "Global"

    assert local["today"]["today"] == {"enough": True, "average": 4.0, "bees": 5, "checkins": 5}
    assert country["today"]["today"]["average"] == 3.0 and country["today"]["today"]["bees"] == 10
    assert world["today"]["today"]["bees"] == 16
    assert world["today"]["today"]["average"] == round((20 + 10 + 30) / 16, 2)
    assert len(local["series"]) == 30 and local["series"][-1]["average"] == 4.0

    shares = {s["name"]: s["share"] for s in country["mix"]["shares"]}
    assert shares == {"mad": 0, "upset": 0.5, "neutral": 0, "happy": 0.5, "great": 0}

    assert [g["name"] for g in country["ranking"]] == ["Texas", "California"]
    assert [g["name"] for g in world["ranking"]] == ["United Kingdom", "United States"]
    assert local["ranking"] is None
    assert not local["includes_bots"]


def test_floor_hides_figures_from_fewer_than_five_bees(app, client):
    viewer(client)
    make_bees(app, 4, mood=5)
    data = get(client)
    local = data["areas"]["local"]
    assert local["today"]["today"] == {"enough": False}
    assert local["bees"] is None and local["enough"] is False
    assert local["mix"] == {"enough": False}
    assert all(d == {"date": d["date"], "enough": False} for d in local["series"])
    assert data["areas"]["global"]["ranking"] == []
    # A fifth bee unlocks it.
    make_bees(app, 1, mood=1, prefix="fifth")
    local = get(client)["areas"]["local"]
    assert local["today"]["today"]["bees"] == 5 and local["today"]["today"]["average"] == 4.2


def test_floor_counts_people_not_check_ins(app, client):
    viewer(client)
    with app.app_context():
        u = User(email="busy@example.com", region="Texas", country_code="US", timezone="Europe/London")
        db.session.add(u)
        db.session.flush()
        today = local_today(u)
        for slot in ("morning", "afternoon", "night"):
            db.session.add(MoodEntry(user_id=u.id, date=today, slot=slot, mood=4, is_public=True))
        db.session.commit()
    make_bees(app, 3)
    assert get(client)["areas"]["local"]["today"]["today"] == {"enough": False}


def test_private_check_ins_never_count(app, client):
    viewer(client)
    make_bees(app, 5, mood=5)
    make_bees(app, 10, mood=1, public=False, prefix="private")
    data = get(client)
    assert data["areas"]["local"]["today"]["today"]["average"] == 5.0
    assert data["areas"]["global"]["today"]["today"]["bees"] == 5


def test_no_personal_data(app, client):
    me = viewer(client)
    emails = make_bees(app, 6, mood=4, note="my very private note", bot=True)
    with app.app_context():
        ids = [u.id for u in db.session.execute(db.select(User)).scalars()]
        db.session.add(CommunityEvent(scope="local", region="Texas", country_code="US",
                                      date=local_today(db.session.get(User, ids[0])), title="Rodeo"))
        db.session.commit()
    body = json.dumps(get(client))
    for secret in [*emails, me["email"], "my very private note", "Secret Street", "30.27", "-97.74", "Austin"]:
        assert secret not in body

    def keys(node):
        if isinstance(node, dict):
            for k, v in node.items():
                yield k
                yield from keys(v)
        elif isinstance(node, list):
            for v in node:
                yield from keys(v)
    found = set(keys(json.loads(body)))
    assert not found & {"id", "user_id", "email", "note", "notes", "latitude", "longitude", "place_name"}


def test_bots_are_marked(app, client):
    viewer(client)
    make_bees(app, 5, region="California", bot=True)
    make_bees(app, 5)
    data = get(client)
    assert data["areas"]["local"]["includes_bots"] is False
    assert data["areas"]["country"]["includes_bots"] is True
    assert data["areas"]["global"]["includes_bots"] is True


def test_changes_vs_yesterday_and_last_week(app, client):
    viewer(client)
    make_bees(app, 5, days=(0, 1, 7), mood=lambda off: {0: 4, 1: 2, 7: 5}[off])
    t = get(client)["areas"]["local"]["today"]
    assert t["vs_yesterday_pct"] == 100.0
    assert t["vs_last_week_pct"] == -20.0


def test_without_area_only_global(app, client):
    viewer(client, location=None)
    make_bees(app, 5)
    areas = get(client)["areas"]
    assert areas["local"] == {"name": "Your area", "available": False, "reason": "no_area"}
    assert areas["country"]["available"] is False
    assert areas["global"]["available"] is True


def test_device_location_has_no_region(app, client):
    viewer(client, location={"latitude": 30.27, "longitude": -97.74, "country_code": "US",
                             "country_name": "United States"})
    areas = get(client)["areas"]
    assert areas["local"]["reason"] == "no_region"
    assert areas["country"]["available"] is True


def test_event_before_and_after(app, client):
    viewer(client)
    # Event 10 days ago. 3 days before: mood 2. Day of and 2 after: mood 4.
    def mood(off):
        return 4 if off <= 10 else 2
    make_bees(app, 6, days=range(5, 14), mood=mood)
    make_bees(app, 5, region="California", days=range(5, 14), mood=3)
    with app.app_context():
        today = local_today(db.session.get(User, 1))
        ev_day = today - timedelta(days=10)
        db.session.add_all([
            CommunityEvent(scope="local", region="Texas", country_code="US", date=ev_day, title="Texas vote"),
            CommunityEvent(scope="local", region="Ohio", country_code="US", date=ev_day, title="Ohio vote"),
            CommunityEvent(scope="country", country_code="US", date=ev_day, title="Holiday"),
            CommunityEvent(scope="global", date=ev_day, title="Final"),
            CommunityEvent(scope="country", country_code="GB", date=ev_day, title="UK thing"),
            CommunityEvent(scope="global", date=today - timedelta(days=60), title="Too old"),
        ])
        db.session.commit()
    areas = get(client)["areas"]

    local = areas["local"]["events"]
    assert [e["title"] for e in local] == ["Texas vote"]
    e = local[0]
    assert e["before"]["average"] == 2.0 and e["after"]["average"] == 4.0 and e["change_pct"] == 100.0
    assert e["before"]["bees"] == 6 and e["after"]["hard_share"] == 0 and e["after"]["good_share"] == 1
    assert e["date"] == (today - timedelta(days=10)).isoformat()

    country = {e["title"]: e for e in areas["country"]["events"]}
    assert set(country) == {"Texas vote", "Ohio vote", "Holiday"}
    assert country["Texas vote"]["change_pct"] == 100.0       # summarised on Texas alone
    assert country["Ohio vote"]["enough"] is False            # nobody in Ohio
    assert country["Holiday"]["before"]["average"] == round((6 * 2 + 5 * 3) / 11, 2)

    assert [e["title"] for e in areas["global"]["events"]] == ["Final"]


def test_event_window_under_floor(app, client):
    viewer(client)
    make_bees(app, 4, days=range(0, 6))
    with app.app_context():
        db.session.add(CommunityEvent(scope="local", region="Texas", country_code="US",
                                      date=local_today(db.session.get(User, 1)) - timedelta(days=3), title="X"))
        db.session.commit()
    e = get(client)["areas"]["local"]["events"][0]
    assert e["enough"] is False and e["before"] == {"enough": False} and "change_pct" not in e
