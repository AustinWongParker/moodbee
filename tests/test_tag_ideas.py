"""Tag ideas: popular names need MIN_USERS real users, never the user's own tags, plain names only, then the pool."""
from app.api import tag_ideas as ti
from app.models import Tag, User, db
from conftest import post, sign_in


def users_with_tag(app, name, n, category="activity", bots=False):
    with app.app_context():
        for i in range(n):
            u = User(email=f"{name.replace(' ', '')}{i}{'bot' if bots else ''}@example.com", is_bot=bots)
            u.tags.append(Tag(name=name, category=category))
            db.session.add(u)
        db.session.commit()


def get_ideas(client):
    r = client.get("/api/tag-ideas")
    assert r.status_code == 200
    return r.get_json()["ideas"]


def test_needs_sign_in(client):
    assert client.get("/api/tag-ideas").status_code == 401


def test_pool_ideas_skip_the_users_own_tags(client):
    sign_in(client)  # has the starter tags (coffee, exercise...)
    ideas = get_ideas(client)
    names = [i["name"] for i in ideas]
    assert len(names) == len(set(names))
    assert "coffee" not in names and "exercise" not in names
    pool = {n for names_ in ti.IDEA_POOL.values() for n in names_}
    assert set(names) <= pool and len(names) == len(pool)
    assert all(i["category"] in ("activity", "food", "social", "sleep", "other") for i in ideas)
    post(client, "/api/tags", {"name": "Yoga", "category": "activity"})
    assert "yoga" not in [i["name"] for i in get_ideas(client)]  # case ignored


def test_popular_needs_enough_real_users(app, client):
    sign_in(client)
    users_with_tag(app, "board games", ti.MIN_USERS - 1, "social")
    users_with_tag(app, "pottery class", ti.MIN_USERS, "activity")
    users_with_tag(app, "bot thing", 10, bots=True)  # simulated users don't count
    ideas = get_ideas(client)
    popular = [i for i in ideas if i["popular"]]
    assert popular == [{"name": "pottery class", "category": "activity", "popular": True}]
    assert ideas[0]["name"] == "pottery class"  # popular first, then the pool
    assert "board games" not in [i["name"] for i in ideas] and "bot thing" not in [i["name"] for i in ideas]


def test_popular_only_plain_names(app, client):
    sign_in(client)
    for odd in ("call 555 1234", "x", "see me@mail.com", "www.example.com"):
        users_with_tag(app, odd, ti.MIN_USERS + 1)
    assert not [i for i in get_ideas(client) if i["popular"]]


def test_popular_skips_a_tag_the_user_has(app, client):
    sign_in(client)
    users_with_tag(app, "pottery class", ti.MIN_USERS)
    post(client, "/api/tags", {"name": "Pottery Class", "category": "other"})
    assert "pottery class" not in [i["name"].lower() for i in get_ideas(client)]
