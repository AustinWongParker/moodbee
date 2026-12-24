"""What's buzzing map layers in web/img/map: present, readable, small, served by moodbee, never precached."""
import json
import re

from app import config, pwa

MAP = config.WEB_DIR / "img" / "map"
TILES = MAP / "tiles"
INDEX = json.loads((TILES / "index.json").read_text(encoding="utf-8"))
KB = 1024

# What a phone downloads before it zooms in: outlines plus big cities.
EAGER_BUDGET = 1300 * KB
TILE_BUDGET = 80 * KB        # any one square of any layer
TOTAL_BUDGET = 7 * KB * KB   # every tile together, on disk


def test_index_lists_every_tile_and_nothing_else():
    assert set(INDEX) == {"towns", "airports", "roads-major", "roads-minor", "lakes-big", "lakes-small",
                          "rivers-big", "rivers-small", "counties", "parks"}
    for name, info in INDEX.items():
        assert 4 <= info["zoom"] <= 8, name
        on_disk = {p.stem for p in (TILES / name).glob("*.json")}
        assert on_disk == set(info["tiles"]), name
        assert set(info["wide"]) <= on_disk
        for key in info["tiles"]:
            assert re.fullmatch(r"-?\d+_-?\d+", key)


def test_tiles_parse_and_hold_what_the_page_expects():
    for name in INDEX:
        for path in (TILES / name).glob("*.json"):
            records = json.loads(path.read_text(encoding="utf-8"))
            assert records, path
            for r in records:
                if name == "towns":
                    text, z, lon, lat = r
                    assert text and 6 <= z <= 9
                elif name == "airports":
                    text, code, z, lon, lat = r
                    assert text and z in (7, 8)
                else:
                    parts = r[-1]
                    assert isinstance(r[0], int) and parts
                    assert all(len(p) >= 4 and len(p) % 2 == 0 and all(isinstance(v, int) for v in p) for p in parts)
                    continue
                assert -180 <= lon <= 180 and -90 <= lat <= 90


def test_cities_are_big_places_only():
    cities = json.loads((MAP / "cities.json").read_text(encoding="utf-8"))
    names = {c[0] for c in cities}
    assert {"Houston", "Dallas", "Austin", "London", "Tokyo"} <= names
    assert all(c[1] <= 5 for c in cities)


def test_texas_towns_are_there_to_tell_apart():
    names = set()
    for key in ("-20_6", "-20_5", "-19_6"):
        names |= {t[0] for t in json.loads((TILES / "towns" / f"{key}.json").read_text(encoding="utf-8"))}
    assert {"Round Rock", "San Marcos", "Georgetown", "Pflugerville"} <= names


def test_sizes_stay_small():
    eager = sum((MAP / n).stat().st_size for n in ("countries.geojson", "states.geojson", "cities.json"))
    assert eager <= EAGER_BUDGET
    assert (TILES / "index.json").stat().st_size <= 60 * KB
    total = 0
    for path in TILES.rglob("*.json"):
        size = path.stat().st_size
        assert size <= TILE_BUDGET, path
        total += size
    assert total <= TOTAL_BUDGET


def test_served_by_moodbee(client):
    r = client.get("/img/map/tiles/index.json")
    assert r.status_code == 200
    assert r.get_json() == INDEX
    assert client.get("/img/map/tiles/roads-major/-10_3.json").status_code == 200


def test_not_in_the_offline_shell():
    assert "img/map/" in pwa.SHELL_SKIP


def test_page_credits_every_source():
    html = (config.WEB_DIR / "pages" / "buzzing.html").read_text(encoding="utf-8")
    assert "Natural Earth" in html and "US Census Bureau" in html
    readme = (MAP / "README.md").read_text(encoding="utf-8")
    for source in ("ne_10m_populated_places", "ne_10m_roads", "ne_10m_parks_and_protected_lands_area",
                   "ne_10m_airports", "ne_10m_lakes", "ne_10m_rivers_lake_centerlines", "cb_2023_us_county_5m",
                   "sub-est2023", "2023_Gaz_place_national"):
        assert source in readme, source
