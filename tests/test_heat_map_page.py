"""Community and What's buzzing are one page, the Heat Map: the map, then Community trends under it."""
from conftest import sign_in


def test_heat_map_page_has_map_and_community(client):
    sign_in(client)
    html = client.get("/buzzing").get_data(as_text=True)
    assert "<h1>Heat Map</h1>" in html
    assert 'id="buzz-map"' in html and 'id="community"' in html
    assert html.index('id="buzz-map"') < html.index('id="community"')  # community trends under the map
    assert "/js/pages/community.js" in html and "/css/pages/community.css" in html


def test_old_community_link_goes_to_the_heat_map(client):
    sign_in(client)
    r = client.get("/community")
    assert r.status_code == 302 and r.headers["Location"].endswith("/buzzing#community")
