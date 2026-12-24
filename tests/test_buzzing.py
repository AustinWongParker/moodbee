"""What's buzzing map API: only public check-ins, coarse places, no personal data, area filters, a cap."""
import itertools
from datetime import timedelta

from conftest import sign_in

from app.api import buzzing
from app.models import MoodEntry, User, db, utcnow

AUSTIN = dict(latitude=30.27, longitude=-97.74, place_name="Austin, Texas, United States", region="Texas",
              country_code="US", country_name="United States")
DALLAS = dict(latitude=32.78, longitude=-96.80, place_name="Dallas, Texas, United States", region="Texas",
              country_code="US", country_name="United States")
DENVER = dict(latitude=39.74, longitude=-104.99, place_name="Denver, Colorado, United States", region="Colorado",
              country_code="US", country_name="United States")
LONDON = dict(latitude=51.51, longitude=-0.13, place_name="London, England, United Kingdom", region="England",
              country_code="GB", country_name="United Kingdom")


_days = itertools.count(1)


def add_user(email, area=None, bot=False, tz="UTC"):
    user = User(email=email, timezone=tz, is_bot=bot, **(area or {}))
    db.session.add(user)
    db.session.flush()
    return user


def add_entry(user, mood=4, note="Lovely day", public=True, hours_ago=1):
    """A check-in saved hours_ago. Its date is a later day (a new one each time, so the user's slots never
    clash), so its slot's usual time is after the save time and the save time is what counts."""
    moment = utcnow() - timedelta(hours=hours_ago)
    # Count from today, not from the save time: near midnight two save times fall on different days, and
    # counting from those could give two check-ins of one user the same date and slot.
    day, slot = utcnow().date() + timedelta(days=next(_days)), "night"
    entry = MoodEntry(user_id=user.id, date=day, slot=slot, mood=mood, note=note, is_public=public,
                      created_at=moment, updated_at=moment)
    db.session.add(entry)
    db.session.flush()
    return entry


def set_viewer(app, email, area):
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == email)).scalar_one()
        for k, v in area.items():
            setattr(user, k, v)
        db.session.commit()


def get(client, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.get(f"/api/buzzing?{query}")


def test_needs_sign_in(client):
    assert client.get("/api/buzzing").status_code == 401


def test_only_public_check_ins(app, client):
    sign_in(client)
    with app.app_context():
        a = add_user("a@example.com", AUSTIN)
        add_entry(a, note="shared")
        add_entry(add_user("b@example.com", AUSTIN), note="secret", public=False)
        add_entry(add_user("c@example.com"), note="no area")  # public but no area: can't be placed
        db.session.commit()
    r = get(client, scope="global")
    assert r.status_code == 200, r.get_json()
    notes = [p["note"] for p in r.get_json()["points"]]
    assert notes == ["shared"]


def test_no_personal_data_and_coarse_location(app, client):
    sign_in(client)
    with app.app_context():
        user = add_user("private.person@example.com", dict(AUSTIN, latitude=30.2849, longitude=-97.7341))
        for h in (1, 2, 3):
            add_entry(user, hours_ago=h)
        # Two neighbours in the same 0.1° square, so its points stay on the fine grid (see the sparse test).
        for i in range(2):
            add_entry(add_user(f"neighbour{i}@example.com", dict(AUSTIN, latitude=30.31, longitude=-97.68)))
        db.session.commit()
    data = get(client, scope="global").get_json()
    text = str(data)
    assert "private.person" not in text and "example.com" not in text
    for p in data["points"]:
        assert set(p) == {"lat", "lon", "mood", "face", "slot", "note", "minutes_ago", "place", "region",
                          "country_code", "simulated", "hive"}
        assert p["place"] == "Austin, Texas"
        # Within the jitter of the 0.1° grid point, never the real spot.
        assert abs(p["lat"] - 30.3) <= buzzing.JITTER + 1e-9
        assert abs(p["lon"] - -97.7) <= buzzing.JITTER + 1e-9
        assert (p["lat"], p["lon"]) != (30.2849, -97.7341)
        assert p["minutes_ago"] % 5 == 0


def test_jitter_is_stable_and_spreads_points(app):
    first = buzzing.coarse_point(7, 30.27, -97.74, "k")
    assert first == buzzing.coarse_point(7, 30.27, -97.74, "k")
    spots = {buzzing.coarse_point(i, 30.27, -97.74, "k") for i in range(50)}
    assert len(spots) > 40
    # A different secret gives different spots, so the jitter can't be undone from the public code.
    assert buzzing.coarse_point(7, 30.27, -97.74, "other") != first


def test_area_filters(app, client):
    sign_in(client)
    set_viewer(app, "bee@example.com", AUSTIN)
    with app.app_context():
        for email, area in (("dal@example.com", DALLAS), ("den@example.com", DENVER), ("lon@example.com", LONDON)):
            add_entry(add_user(email, area), note=area["region"])
        db.session.commit()
    notes = lambda scope: sorted(p["note"] for p in get(client, scope=scope).get_json()["points"])  # noqa: E731
    assert notes("local") == ["Texas"]
    assert notes("country") == ["Colorado", "Texas"]
    assert notes("global") == ["Colorado", "England", "Texas"]
    viewer = get(client, scope="local").get_json()["viewer"]
    assert viewer["region"] == "Texas" and viewer["country_code"] == "US"


def test_local_and_country_need_an_area(client):
    sign_in(client)
    assert get(client, scope="local").status_code == 400
    assert get(client, scope="country").status_code == 400
    r = get(client, scope="global")
    assert r.status_code == 200 and r.get_json()["viewer"] is None


def test_bad_parameters(client):
    sign_in(client)
    assert get(client, scope="moon").status_code == 400
    assert get(client, hours="5").status_code == 400
    assert get(client, hours="abc").status_code == 400


def test_time_window(app, client):
    sign_in(client)
    with app.app_context():
        user = add_user("t@example.com", LONDON)
        add_entry(user, note="today", hours_ago=2)
        add_entry(user, note="three days ago", hours_ago=72)
        add_entry(user, note="last month", hours_ago=24 * 30)
        db.session.commit()
    day = sorted(p["note"] for p in get(client, hours=24).get_json()["points"])
    week = sorted(p["note"] for p in get(client, hours=168).get_json()["points"])
    assert day == ["today"]
    assert week == ["three days ago", "today"]


def test_future_slots_wait_for_their_time():
    """A night check-in saved at 7pm counts as 7pm; one filled in for yesterday morning counts as 9am then."""
    user = User(email="x@example.com", timezone="UTC")
    now = utcnow().replace(hour=19, minute=0, second=0, microsecond=0)
    tonight = MoodEntry(date=now.date(), slot="night", created_at=now)
    assert buzzing.estimated_time(tonight, user) == now
    yesterday = MoodEntry(date=now.date() - timedelta(days=1), slot="morning", created_at=now)
    assert buzzing.estimated_time(yesterday, user) == now.replace(hour=9) - timedelta(days=1)


def test_cap_and_simulated_count(app, client, monkeypatch):
    monkeypatch.setattr(buzzing, "MAX_POINTS", 5)
    sign_in(client)
    with app.app_context():
        for i in range(8):
            add_entry(add_user(f"bot{i}@bots.moodbee.invalid", AUSTIN, bot=True), hours_ago=1 + i)
        add_entry(add_user("real@example.com", AUSTIN), note="most recent", hours_ago=0.5)
        db.session.commit()
    data = get(client).get_json()
    assert len(data["points"]) == 5
    assert data["total"] == 9 and data["capped"] is True and data["limit"] == 5
    assert data["points"][0]["note"] == "most recent"  # newest first
    assert data["points"][0]["simulated"] is False
    assert data["simulated"] == 4


def test_long_notes_are_shortened(app, client):
    sign_in(client)
    with app.app_context():
        add_entry(add_user("long@example.com", LONDON), note="x" * 2000)
        db.session.commit()
    note = get(client).get_json()["points"][0]["note"]
    assert len(note) == buzzing.NOTE_PREVIEW and note.endswith("…")


# --- Heat map and hives ---

def test_hex_cells_round_trip():
    """Every place falls in the hexagon whose corners surround it, and neighbours are size degrees apart."""
    for lat, lon in ((30.3, -97.7), (51.5, -0.1), (-33.9, 151.2), (0.0, 0.0)):
        for size in buzzing.HEAT_SIZES:
            q, r = buzzing.hex_cell(lat, lon, size)
            ring = buzzing.hex_ring(q, r, size)
            lats = [c[0] for c in ring]
            lons = [c[1] for c in ring]
            assert min(lats) <= lat <= max(lats) and min(lons) <= lon <= max(lons)
    assert buzzing.hex_cell(0, 0, 1) != buzzing.hex_cell(0, 1.01, 1)


def heat_cells(data, size):
    return next(level["cells"] for level in data["heat"]["levels"] if level["size"] == size)


def test_heat_hides_cells_with_few_users(app, client):
    sign_in(client)
    with app.app_context():
        # Two people in London check in a lot: still too few users to light up.
        for i in range(2):
            user = add_user(f"lon{i}@example.com", LONDON)
            for h in range(1, 9):
                add_entry(user, hours_ago=h)
        # Three people in Denver, once each: enough.
        for i in range(3):
            add_entry(add_user(f"den{i}@example.com", DENVER))
        db.session.commit()
    data = get(client).get_json()
    assert data["heat"]["min_bees"] == 3
    for size in buzzing.HEAT_SIZES:
        cells = heat_cells(data, size)
        assert len(cells) == 1, size
        assert cells[0]["bees"] == 3 and cells[0]["checkins"] == 3
        lats = [c[0] for c in cells[0]["ring"]]
        assert min(lats) <= 39.7 <= max(lats)  # it's Denver's cell, not London's


def test_hive_needs_more_than_ten_users_not_check_ins(app, client):
    sign_in(client)
    with app.app_context():
        # Austin: 11 different users. Dallas: 10 users with 4 check-ins each (40 check-ins, still no hive).
        for i in range(11):
            add_entry(add_user(f"aus{i}@example.com", AUSTIN), mood=5 if i < 6 else 2, note=f"austin {i}",
                      hours_ago=1 + i)
        for i in range(10):
            user = add_user(f"dal{i}@example.com", DALLAS)
            for h in range(1, 5):
                add_entry(user, hours_ago=h)
        db.session.commit()
    data = get(client).get_json()
    assert data["hive_min_bees"] == 11
    assert [h["place"] for h in data["hives"]] == ["Austin, Texas"]
    hive = data["hives"][0]
    assert hive["bees"] == 11 and hive["checkins"] == 11
    assert hive["mix"] == {"1": 0, "2": 5, "3": 0, "4": 0, "5": 6}
    assert hive["mood"] == round((6 * 5 + 5 * 2) / 11, 1) and hive["face"] == "happy4"
    assert [n["note"] for n in hive["notes"]] == [f"austin {i}" for i in range(buzzing.HIVE_NOTES)]  # newest first
    assert abs(hive["lat"] - 30.3) < 0.01 and abs(hive["lon"] - -97.7) < 0.01
    # Austin's points know their hive; Dallas's don't have one.
    by_place = {}
    for p in data["points"]:
        by_place.setdefault(p["place"], set()).add(p["hive"])
    assert by_place == {"Austin, Texas": {hive["id"]}, "Dallas, Texas": {None}}


def test_hives_and_heat_have_no_personal_data(app, client):
    sign_in(client)
    with app.app_context():
        for i in range(12):
            user = add_user(f"secret.bee{i}@example.com", dict(AUSTIN, latitude=30.2849, longitude=-97.7341))
            add_entry(user, note="shared note")
            add_entry(user, note="private note", public=False)
        db.session.commit()
    data = get(client).get_json()
    text = str({"heat": data["heat"], "hives": data["hives"]})
    assert "secret.bee" not in text and "example.com" not in text and "private note" not in text
    assert "30.2849" not in text and "-97.7341" not in text
    hive = data["hives"][0]
    assert set(hive) == {"id", "place", "country_code", "lat", "lon", "bees", "checkins", "mood", "face", "mix",
                         "notes", "simulated_bees"}
    for note in hive["notes"]:
        assert set(note) == {"mood", "face", "slot", "note", "minutes_ago", "simulated"}
    for level in data["heat"]["levels"]:
        for cell in level["cells"]:
            assert set(cell) == {"ring", "checkins", "bees"}


def test_hives_and_heat_follow_scope_and_time(app, client):
    sign_in(client)
    set_viewer(app, "bee@example.com", DENVER)
    with app.app_context():
        for i in range(11):
            add_entry(add_user(f"aus{i}@example.com", AUSTIN), hours_ago=48)   # this week, not today
        for i in range(11):
            add_entry(add_user(f"lon{i}@example.com", LONDON))
        db.session.commit()
    places = lambda **kw: [h["place"] for h in get(client, **kw).get_json()["hives"]]  # noqa: E731
    cells = lambda **kw: len(heat_cells(get(client, **kw).get_json(), 1))  # noqa: E731
    assert places(scope="global", hours=24) == ["London, England"]
    assert places(scope="global", hours=168) == ["Austin, Texas", "London, England"]
    assert places(scope="country", hours=168) == ["Austin, Texas"]
    assert places(scope="local", hours=168) == []          # Colorado has none
    assert cells(scope="global", hours=168) == 2
    assert cells(scope="country", hours=24) == 0
    assert cells(scope="local", hours=168) == 0


def test_heat_and_hives_count_past_the_point_cap(app, client, monkeypatch):
    monkeypatch.setattr(buzzing, "MAX_POINTS", 3)
    sign_in(client)
    with app.app_context():
        for i in range(12):
            add_entry(add_user(f"aus{i}@example.com", AUSTIN), hours_ago=1 + i)
        db.session.commit()
    data = get(client).get_json()
    assert len(data["points"]) == 3
    assert data["hives"][0]["bees"] == 12
    assert heat_cells(data, 8)[0]["bees"] == 12


RURAL = dict(latitude=31.4421, longitude=-100.4503, place_name="San Angelo, Texas, United States", region="Texas",
             country_code="US", country_name="United States")


def test_points_from_quiet_squares_are_placed_coarser(app, client):
    """Fewer than three people in a 0.1° square: its points go to the middle of the 1° square, not near them."""
    sign_in(client)
    with app.app_context():
        lone = add_user("lone@example.com", RURAL)
        for h in (1, 2, 3, 4):
            add_entry(lone, note="alone out here", hours_ago=h)
        for i in range(3):  # Austin's square has three people: their points stay close
            add_entry(add_user(f"aus{i}@example.com", AUSTIN), note="in town")
        db.session.commit()
    points = get(client).get_json()["points"]
    alone = [p for p in points if p["note"] == "alone out here"]
    town = [p for p in points if p["note"] == "in town"]
    assert len(alone) == 4 and len(town) == 3
    for p in alone:
        # Around the centre of the 31°..32° x -101°..-100° square, never within the fine grid's jitter.
        assert abs(p["lat"] - 31.5) <= buzzing.SPARSE_JITTER + 1e-9
        assert abs(p["lon"] - -100.5) <= buzzing.SPARSE_JITTER + 1e-9
        assert p["place"] == "San Angelo, Texas"
    assert len({(p["lat"], p["lon"]) for p in alone}) == 4  # still spread out, and stable
    for p in town:
        assert abs(p["lat"] - 30.3) <= buzzing.JITTER + 1e-9 and abs(p["lon"] - -97.7) <= buzzing.JITTER + 1e-9
    assert points == get(client).get_json()["points"]


def test_quiet_square_counts_people_not_check_ins_or_the_window_outside(app, client):
    """Two people with many check-ins are still a quiet square; someone from last week doesn't count today."""
    sign_in(client)
    with app.app_context():
        for i in range(2):
            user = add_user(f"pair{i}@example.com", AUSTIN)
            for h in range(1, 6):
                add_entry(user, note="pair", hours_ago=h)
        add_entry(add_user("old@example.com", AUSTIN), note="old", hours_ago=72)
        db.session.commit()
    today = [p for p in get(client, hours=24).get_json()["points"] if p["note"] == "pair"]
    assert len(today) == 10
    for p in today:  # the middle of the 30°..31° x -98°..-97° square
        assert abs(p["lat"] - 30.5) <= buzzing.SPARSE_JITTER + 1e-9
        assert abs(p["lon"] - -97.5) <= buzzing.SPARSE_JITTER + 1e-9
    week = [p for p in get(client, hours=168).get_json()["points"] if p["note"] == "pair"]
    assert all(abs(p["lat"] - 30.3) <= buzzing.JITTER + 1e-9 for p in week)  # three people this week


def test_answer_is_cached_per_area_and_viewer_area_is_not(tmp_path):
    """The map is the same for everyone in one area for a minute; the viewer's own area is never shared."""
    from conftest import make_app
    app = make_app(tmp_path, PUBLIC_CACHE_SECONDS=60)
    client = app.test_client()
    sign_in(client)
    set_viewer(app, "bee@example.com", AUSTIN)
    with app.app_context():
        add_entry(add_user("a@example.com", AUSTIN), note="first")
        db.session.commit()
    first = get(client, scope="local").get_json()
    with app.app_context():
        add_entry(add_user("b@example.com", AUSTIN), note="second")
        db.session.commit()
    again = get(client, scope="local").get_json()
    assert [p["note"] for p in again["points"]] == ["first"]          # from the cache
    assert [p["note"] for p in get(client, scope="country").get_json()["points"]] == ["second", "first"]
    assert first["viewer"]["region"] == "Texas"

    other = app.test_client()
    sign_in(other, "other@example.com")
    set_viewer(app, "other@example.com", DENVER)
    theirs = get(other, scope="local").get_json()
    assert theirs["viewer"]["region"] == "Colorado" and theirs["points"] == []   # Colorado's own answer
    assert get(client, scope="local").get_json()["viewer"]["region"] == "Texas"


def test_cache_can_be_turned_off(app, client):
    sign_in(client)  # the test app has PUBLIC_CACHE_SECONDS=0
    with app.app_context():
        add_entry(add_user("a@example.com", AUSTIN), note="first")
        db.session.commit()
    get(client)
    with app.app_context():
        add_entry(add_user("b@example.com", AUSTIN), note="second")
        db.session.commit()
    assert [p["note"] for p in get(client).get_json()["points"]] == ["second", "first"]


def test_device_location_shows_no_coordinates_on_the_map():
    from types import SimpleNamespace
    from app.api.buzzing import rough_place
    user = SimpleNamespace(place_name=None, region=None, country_name=None)
    assert rough_place(user) == "Somewhere"
