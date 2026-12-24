"""Build the extra What's buzzing map layers in web/img/map/ from public-domain downloads.

    python scripts/build_map_layers.py <folder with the raw downloads>

The folder needs (see web/img/map/README.md for where each comes from):
    ne_10m_populated_places.geojson, ne_10m_roads.geojson, ne_10m_parks_and_protected_lands_area.geojson,
    ne_10m_airports.geojson, ne_10m_lakes.geojson, ne_10m_lakes_north_america.geojson,
    ne_10m_rivers_lake_centerlines.geojson        (Natural Earth, github.com/nvkelso/natural-earth-vector, geojson/)
    cb_2023_us_county_5m.zip                       (US Census Bureau cartographic boundary file)
    2023_Gaz_place_national.zip, sub-est2023.csv   (US Census Bureau gazetteer and city population estimates)

Writes:
    web/img/map/cities.json                   big cities, loaded with the outlines: [[name, zoom, lon, lat], ...]
    web/img/map/tiles/index.json              each tiled layer's first zoom, tile size, tiles, and the extent of
                                              any tile whose shapes reach past its own square
    web/img/map/tiles/<layer>/<x>_<y>.json    one square of a layer, loaded only when it is in view

Points in tiles are [name, ..., lon, lat]. Lines and polygons are [..., parts], each part a flat list of whole
thousandths of a degree: the first point, then the difference to each next one (x, y, dx, dy, dx, dy, ...).
A polygon's parts are its rings, to be filled even-odd. Uses only the standard library.
Never commit the raw downloads.
"""
import csv
import io
import json
import math
import re
import shutil
import struct
import sys
import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "web" / "img" / "map"


# --- geometry ------------------------------------------------------------------------------------

def simplify(points, tol):
    """Douglas-Peucker, iterative. points: [[x, y], ...]."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    t2 = tol * tol
    while stack:
        a, b = stack.pop()
        ax, ay = points[a]
        bx, by = points[b]
        dx, dy = bx - ax, by - ay
        dd = dx * dx + dy * dy
        best, far = -1.0, -1
        for i in range(a + 1, b):
            px, py = points[i]
            if dd == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = ((px - ax) * dx + (py - ay) * dy) / dd
                t = max(0.0, min(1.0, t))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d > best:
                best, far = d, i
        if best > t2:
            keep[far] = True
            stack.append((a, far))
            stack.append((far, b))
    return [p for p, k in zip(points, keep) if k]


def rnd(points, digits):
    out = []
    for x, y in points:
        p = [round(x, digits), round(y, digits)]
        if not out or out[-1] != p:
            out.append(p)
    return out


def ring_area(ring):
    return abs(sum(ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1] for i in range(len(ring) - 1))) / 2


def shrink_line(line, tol, digits):
    line = rnd(simplify(line, tol), digits)
    return line if len(line) >= 2 else None


def shrink_polygon(poly, tol, digits, min_area):
    rings = []
    for i, ring in enumerate(poly):
        ring = rnd(simplify(ring, tol), digits)
        if len(ring) < 4 or ring_area(ring) < min_area:
            if i == 0:
                return None   # no outer ring: drop the whole polygon
            continue
        rings.append(ring)
    return rings


def shrink_geometry(geom, tol, digits, min_area=0.0):
    t, c = geom["type"], geom["coordinates"]
    if t == "LineString":
        c = shrink_line(c, tol, digits)
        return c and {"type": "LineString", "coordinates": c}
    if t == "MultiLineString":
        parts = [p for p in (shrink_line(l, tol, digits) for l in c) if p]
        if not parts:
            return None
        return {"type": "LineString", "coordinates": parts[0]} if len(parts) == 1 else {"type": "MultiLineString", "coordinates": parts}
    if t == "Polygon":
        c = shrink_polygon(c, tol, digits, min_area)
        return c and {"type": "Polygon", "coordinates": c}
    if t == "MultiPolygon":
        parts = [p for p in (shrink_polygon(poly, tol, digits, min_area) for poly in c) if p]
        if not parts:
            return None
        return {"type": "Polygon", "coordinates": parts[0]} if len(parts) == 1 else {"type": "MultiPolygon", "coordinates": parts}
    raise ValueError(t)


def all_points(geom):
    c = geom["coordinates"]
    t = geom["type"]
    if t == "Point":
        yield c
    elif t == "LineString":
        yield from c
    elif t in ("MultiLineString", "Polygon"):
        for part in c:
            yield from part
    else:
        for poly in c:
            for ring in poly:
                yield from ring


def bbox(geom):
    xs, ys = zip(*all_points(geom))
    return [min(xs), min(ys), max(xs), max(ys)]


# --- reading -------------------------------------------------------------------------------------

def load(raw, name):
    return json.loads((raw / f"{name}.geojson").read_text(encoding="utf-8"))["features"]


def read_shapefile(zip_path):
    """The polygons and attributes of a zipped polygon shapefile (shape type 5), as GeoJSON features."""
    z = zipfile.ZipFile(zip_path)
    shp = z.read(next(n for n in z.namelist() if n.endswith(".shp")))
    dbf = z.read(next(n for n in z.namelist() if n.endswith(".dbf")))
    # dBase attributes
    count, header_len, record_len = struct.unpack("<xxxxIHH", dbf[:12])
    fields = []
    pos = 32
    while dbf[pos] != 0x0D:
        name = dbf[pos:pos + 11].split(b"\0")[0].decode()
        fields.append((name, dbf[pos + 16]))
        pos += 32
    records = []
    for i in range(count):
        rec = dbf[header_len + i * record_len: header_len + (i + 1) * record_len]
        off = 1
        row = {}
        for name, size in fields:
            row[name] = rec[off:off + size].decode("utf-8", "replace").strip()
            off += size
        records.append(row)
    # shapes
    features = []
    pos = 100
    i = 0
    while pos < len(shp):
        _, length = struct.unpack(">ii", shp[pos:pos + 8])
        body = shp[pos + 8: pos + 8 + length * 2]
        pos += 8 + length * 2
        shape_type = struct.unpack("<i", body[:4])[0]
        props = records[i]
        i += 1
        if shape_type != 5:
            continue
        nparts, npoints = struct.unpack("<ii", body[36:44])
        parts = list(struct.unpack(f"<{nparts}i", body[44:44 + 4 * nparts]))
        pts = struct.unpack(f"<{2 * npoints}d", body[44 + 4 * nparts: 44 + 4 * nparts + 16 * npoints])
        coords = [[pts[2 * k], pts[2 * k + 1]] for k in range(npoints)]
        rings = [coords[a:b] for a, b in zip(parts, parts[1:] + [npoints])]
        # Shapefile outer rings run clockwise; a counter-clockwise ring is a hole in the polygon before it.
        polys = []
        for ring in rings:
            signed = sum(ring[k][0] * ring[k + 1][1] - ring[k + 1][0] * ring[k][1] for k in range(len(ring) - 1))
            if signed <= 0 or not polys:
                polys.append([ring])
            else:
                polys[-1].append(ring)
        geom = {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}
        features.append({"type": "Feature", "properties": props, "geometry": geom})
    return features


# --- layers --------------------------------------------------------------------------------------

def town_zoom(pop):
    for z, least in ((4, 1_000_000), (5, 300_000), (6, 100_000), (7, 40_000), (8, 20_000), (9, 10_000)):
        if pop >= least:
            return z
    return None


SUFFIX = re.compile(r" (city|town|village|borough|municipality|urban county|consolidated government|"
                    r"metropolitan government|unified government|city and borough|plantation|township)$")


def towns(raw):
    """[name, z, lon, lat]: US places from the Census (10,000 people or more), elsewhere Natural Earth."""
    out = []
    for f in load(raw, "ne_10m_populated_places"):
        p = f["properties"]
        if p["ISO_A2"] == "US" or p["ADM0_A3"] == "USA":
            continue
        name = " ".join((p["NAME"] or p["NAMEASCII"]).split())   # "Ft.  Worth" has two spaces
        out.append([name, max(3, min(9, round(p["MIN_ZOOM"]))), p["LONGITUDE"], p["LATITUDE"]])
    gaz = {}
    with zipfile.ZipFile(raw / "2023_Gaz_place_national.zip") as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
        row = {k.strip(): v.strip() for k, v in row.items()}
        gaz[row["GEOID"]] = (float(row["INTPTLONG"]), float(row["INTPTLAT"]))
    with open(raw / "sub-est2023.csv", encoding="latin-1") as fh:
        for row in csv.DictReader(fh):
            if row["SUMLEV"] != "162":
                continue
            z = town_zoom(int(row["POPESTIMATE2023"]))
            where = gaz.get(row["STATE"] + row["PLACE"])
            if z is None or where is None:
                continue
            name = row["NAME"].replace(" (balance)", "").split("/")[0]
            name = SUFFIX.sub("", name).replace(" metro government", "").replace(" metropolitan government", "")
            out.append([name, z, *where])
    return [[n, z, round(x, 2), round(y, 2)] for n, z, x, y in out]




ROAD_KIND = {"Major Highway": 1, "Beltway": 1, "Bypass": 1, "Road": 1, "Secondary Highway": 2}


def road_label(p):
    if p["sov_a3"] != "USA" or not p["name"]:
        return ""
    num = p["name"].split(";")[0].strip()
    if not re.fullmatch(r"\d{1,3}[A-Z]?", num):
        return ""
    if p["level"] == "Interstate":
        return f"I-{num}"
    if p["level"] == "Federal":
        return f"US {num}"
    return ""


def roads(raw):
    """(z, [kind, label], geometry): kind 1 major highway, 2 secondary."""
    for f in load(raw, "ne_10m_roads"):
        p = f["properties"]
        kind = ROAD_KIND.get(p["type"])
        if not kind:
            continue   # ferries, tracks and unclassified roads
        geom = shrink_geometry(f["geometry"], 0.003, 3)
        if geom:
            z = round(p["min_zoom"]) if kind == 1 else max(7, round(p["min_zoom"]))
            yield min(z, 9), [kind, road_label(p)], geom


def counties(raw):
    for f in read_shapefile(raw / "cb_2023_us_county_5m.zip"):
        geom = shrink_geometry(f["geometry"], 0.003, 3, 0.00002)
        if geom:
            yield 7, [], geom


def lakes(raw):
    seen = set()
    for name in ("ne_10m_lakes", "ne_10m_lakes_north_america"):
        for f in load(raw, name):
            p = f["properties"]
            geom = shrink_geometry(f["geometry"], 0.003, 3, 0.00005)
            if not geom:
                continue
            key = (p.get("name"), *[round(v, 1) for v in bbox(geom)[:2]])
            if key in seen:
                continue   # in both files
            seen.add(key)
            yield min(9, round(p.get("min_zoom") or 7)), [p.get("name") or ""], geom


def rivers(raw):
    for f in load(raw, "ne_10m_rivers_lake_centerlines"):
        p = f["properties"]
        if p["featurecla"] != "River":
            continue
        geom = shrink_geometry(f["geometry"], 0.003, 3)
        if geom:
            yield min(9, round(p["min_zoom"])), [p.get("name") or ""], geom


PARK_SHORT = {" NM & PRES": " National Monument", " N PRES": " National Preserve", " NRRA": " National River",
              " NRA": " Recreation Area", " NM": " National Monument", " NS": " National Seashore",
              " NL": " National Lakeshore"}


def parks(raw):
    for f in load(raw, "ne_10m_parks_and_protected_lands_area"):
        p = f["properties"]
        name = p["name"]
        for short, long in PARK_SHORT.items():
            if name.endswith(short):
                name = name[: -len(short)] + long
                break
        else:
            if p["unit_type"].startswith("National Park"):
                name += " National Park"
        geom = shrink_geometry(f["geometry"], 0.003, 3, 0.0005)
        if geom:
            yield 5, [name], geom


def airports(raw):
    """[name, code, z, lon, lat] for commercial airports (not military-only fields or spaceports)."""
    out = []
    for f in load(raw, "ne_10m_airports"):
        p = f["properties"]
        if "major" not in p["type"] and "mid" not in p["type"]:
            continue
        x, y = f["geometry"]["coordinates"]
        name = p["name"].replace("Int'l", "International")
        out.append([name, p["iata_code"] or "", 7 if "major" in p["type"] else 8, round(x, 2), round(y, 2)])
    return out


# --- writing -------------------------------------------------------------------------------------

def parts_of(geom):
    t, c = geom["type"], geom["coordinates"]
    if t in ("LineString",):
        return [c]
    if t in ("MultiLineString", "Polygon"):
        return c
    return [ring for poly in c for ring in poly]


def encode(part):
    flat = []
    px = py = 0
    for x, y in part:
        ix, iy = round(x * 1000), round(y * 1000)
        flat += [ix - px, iy - py]
        px, py = ix, iy
    return flat


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")


def write_tiles(name, items, zoom, size, index):
    """items: (record, [w, s, e, n]). Each record goes in the tile holding its centre; the index keeps
    each tile's full extent, so a long road is loaded wherever any of it shows."""
    groups = {}
    for record, b in items:
        key = f"{math.floor((b[0] + b[2]) / 2 / size)}_{math.floor((b[1] + b[3]) / 2 / size)}"
        g = groups.setdefault(key, {"items": [], "box": list(b)})
        g["items"].append(record)
        g["box"] = [min(g["box"][0], b[0]), min(g["box"][1], b[1]), max(g["box"][2], b[2]), max(g["box"][3], b[3])]
    tiles, wide = [], {}
    for key, g in sorted(groups.items()):
        write_json(OUT / "tiles" / name / f"{key}.json", g["items"])
        tiles.append(key)
        w, s_, e, n = g["box"]
        x, y = (int(v) for v in key.split("_"))
        if w < x * size or s_ < y * size or e > (x + 1) * size or n > (y + 1) * size:
            wide[key] = [math.floor(w), math.floor(s_), math.ceil(e), math.ceil(n)]   # whole degrees, outward
    index[name] = {"zoom": zoom, "tile": size, "tiles": tiles, "wide": wide}


def shapes(features, keep):
    """Shapes for one tiled layer: (record, extent) with record [z, *meta, parts]."""
    for z, meta, geom in features:
        if keep(z, meta):
            yield [z, *meta, [encode(p) for p in parts_of(geom)]], bbox(geom)


def points(rows):
    return [(row, [row[-2], row[-1], row[-2], row[-1]]) for row in rows]


# name, first zoom, tile size (degrees), which features
SPLITS = {
    "roads":    [("roads-major", 5, 10, lambda z, m: m[0] == 1 and z <= 6),
                 ("roads-minor", 7, 5, lambda z, m: not (m[0] == 1 and z <= 6))],
    "lakes":    [("lakes-big", 4, 20, lambda z, m: z <= 5), ("lakes-small", 7, 5, lambda z, m: z > 5)],
    "rivers":   [("rivers-big", 4, 20, lambda z, m: z <= 5), ("rivers-small", 7, 5, lambda z, m: z > 5)],
    "counties": [("counties", 7, 5, lambda z, m: True)],
    "parks":    [("parks", 5, 10, lambda z, m: True)],
}


def main(raw):
    raw = Path(raw)
    shutil.rmtree(OUT / "tiles", ignore_errors=True)
    index = {}

    every_town = sorted(towns(raw), key=lambda t: t[1])
    write_json(OUT / "cities.json", [t for t in every_town if t[1] <= 5])
    write_tiles("towns", points([t for t in every_town if t[1] > 5]), 6, 5, index)
    write_tiles("airports", points(airports(raw)), 7, 10, index)
    for source, splits in SPLITS.items():
        features = list(globals()[source](raw))
        for name, zoom, size, keep in splits:
            write_tiles(name, shapes(features, keep), zoom, size, index)
    write_json(OUT / "tiles" / "index.json", index)

    for path in (OUT / "cities.json", OUT / "tiles" / "index.json"):
        print(f"{path.relative_to(OUT)}: {path.stat().st_size / 1024:.0f} KB")
    total = 0
    for name in index:
        files = list((OUT / "tiles" / name).glob("*.json"))
        size = sum(p.stat().st_size for p in files)
        total += size
        print(f"tiles/{name}: {len(files)} tiles, {size / 1024:.0f} KB, largest "
              f"{max(p.stat().st_size for p in files) / 1024:.0f} KB")
    print(f"all tiles: {total / 1024:.0f} KB")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
