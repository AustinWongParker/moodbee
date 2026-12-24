"""Draw the heat-map preview for the landing page: web/img/preview/heatmap.svg

    .venv\\Scripts\\python scripts\\build_landing_preview.py

A still picture in the style of What's buzzing: the US state outlines (web/img/map/states.geojson, Natural Earth,
public domain), the honeycomb heat map and a few hives and faces. The busy spots are made up (big cities), not
anyone's check-ins, and the picture says "Sample". One self-contained SVG: no fonts, images or scripts, so it
works under the site's CSP as a plain <img>. Standard library only.
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "web/img/preview/heatmap.svg"
W, H = 960, 560

# Albers equal-area conic for the lower 48 (the usual US map shape).
PHI1, PHI2, PHI0, LAM0 = map(math.radians, (29.5, 45.5, 23.0, -96.0))
N = (math.sin(PHI1) + math.sin(PHI2)) / 2
C = math.cos(PHI1) ** 2 + 2 * N * math.sin(PHI1)
RHO0 = math.sqrt(C - 2 * N * math.sin(PHI0)) / N


def albers(lon, lat):
    phi, lam = math.radians(lat), math.radians(lon)
    rho = math.sqrt(C - 2 * N * math.sin(phi)) / N
    theta = N * (lam - LAM0)
    return rho * math.sin(theta), RHO0 - rho * math.cos(theta)


# (name, lon, lat, how busy 0-1, hive?)
SPOTS = [
    ("Austin", -97.74, 30.27, 1.0, True), ("Houston", -95.37, 29.76, .8, True), ("Dallas", -96.80, 32.78, .75, True),
    ("San Antonio", -98.49, 29.42, .55, False), ("Los Angeles", -118.24, 34.05, .9, True),
    ("San Francisco", -122.42, 37.77, .6, False), ("Seattle", -122.33, 47.61, .45, False),
    ("Phoenix", -112.07, 33.45, .45, False), ("Denver", -104.99, 39.74, .4, False),
    ("Chicago", -87.63, 41.88, .65, False), ("New York", -74.01, 40.71, .95, True),
    ("Boston", -71.06, 42.36, .45, False), ("Washington", -77.04, 38.91, .5, False),
    ("Atlanta", -84.39, 33.75, .5, False), ("Miami", -80.19, 25.76, .6, False), ("Nashville", -86.78, 36.16, .35, False),
    ("Minneapolis", -93.27, 44.98, .3, False), ("Salt Lake City", -111.89, 40.76, .25, False),
]
# A few faces dotted about (mood 1-5), as the map shows shared check-ins.
FACES = [(-97.2, 31.4, 5), (-99.4, 30.6, 4), (-95.9, 30.9, 3), (-117.2, 33.2, 4), (-121.5, 38.6, 5),
         (-87.9, 42.9, 2), (-75.2, 39.9, 4), (-73.1, 41.6, 5), (-84.2, 34.9, 4), (-81.4, 28.5, 3),
         (-104.6, 38.6, 4), (-122.6, 45.5, 3), (-112.0, 34.6, 5), (-90.1, 29.95, 4)]
MOOD_FILL = {1: "#e2665c", 2: "#ee8f5a", 3: "#f3c662", 4: "#c7d86a", 5: "#7cc47a"}
HEAT = ["#f8d55a", "#f0b323", "#e08e0b", "#c46a00", "#8f3f00"]


def rings_of(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return [ring for poly in polys for ring in poly[:1]]  # outer rings only (no state has holes worth drawing)


def main():
    states = [f for f in json.loads((ROOT / "web/img/map/states.geojson").read_text(encoding="utf-8"))["features"]
              if f["properties"]["iso"] == "US" and f["properties"]["name"] not in ("Alaska", "Hawaii")]
    raw = [[albers(lon, lat) for lon, lat in ring] for f in states for ring in rings_of(f["geometry"])]
    xs = [x for r in raw for x, _ in r]
    ys = [y for r in raw for _, y in r]
    pad = 24
    scale = min((W - 2 * pad) / (max(xs) - min(xs)), (H - 2 * pad) / (max(ys) - min(ys)))
    ox = (W - (max(xs) - min(xs)) * scale) / 2
    oy = (H - (max(ys) - min(ys)) * scale) / 2

    def px(lon, lat):
        x, y = albers(lon, lat)
        return ox + (x - min(xs)) * scale, H - (oy + (y - min(ys)) * scale)

    rings = [[px(lon, lat) for lon, lat in ring] for f in states for ring in rings_of(f["geometry"])]

    def inside(x, y):
        hit = False
        for ring in rings:
            for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
                if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                    hit = not hit
        return hit

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           'role="img" aria-label="Sample heat map of the United States: honeycomb cells glow darker where more '
           'people shared a check-in, with hives over Austin, Houston, Dallas, Los Angeles and New York">',
           '<!-- Built by scripts/build_landing_preview.py. Outlines: Natural Earth (public domain). Busy spots made up. -->',
           f'<rect width="{W}" height="{H}" fill="#fffaee"/>']
    # The sea-side honeycomb backdrop, like the map's.
    out.append('<defs><pattern id="comb" width="28" height="48.5" patternUnits="userSpaceOnUse">'
               '<path d="M14 0 L28 8 L28 24.25 L14 32.25 L0 24.25 L0 8 Z M14 32.25 L14 48.5" fill="none" '
               'stroke="#f4c430" stroke-opacity=".22" stroke-width="1.2"/></pattern></defs>')
    out.append(f'<rect width="{W}" height="{H}" fill="url(#comb)"/>')
    d = " ".join("M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in ring) + " Z" for ring in rings)
    out.append(f'<path d="{d}" fill="#fff6d9" stroke="#d99a00" stroke-width="1" stroke-linejoin="round"/>')

    # Heat: pointy-top hexagons on a grid, darker near the busy spots, only over land.
    r = 15
    hw, vh = math.sqrt(3) * r, 1.5 * r
    centres = [(px(lon, lat), busy) for _, lon, lat, busy, _ in SPOTS]
    cells = []
    row = 0
    y = 0.0
    while y < H + r:
        x = (hw / 2) if row % 2 else 0.0
        while x < W + hw:
            heat = sum(b * math.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * (16 + 20 * b) ** 2)) for (cx, cy), b in centres)
            if heat > 0.12 and inside(x, y):
                step = min(4, int(heat / 0.18))
                pts = " ".join(f"{x + r * math.cos(math.radians(a)):.1f},{y + r * math.sin(math.radians(a)):.1f}"
                               for a in range(30, 390, 60))
                cells.append(f'<polygon points="{pts}" fill="{HEAT[step]}"/>')
            x += hw
        y += vh
        row += 1
    out.append('<g fill-opacity=".62" stroke="#1d1c1a" stroke-opacity=".3" stroke-width="1">' + "".join(cells) + "</g>")

    # Faces: a coloured circle with eyes and a mouth that bends with the mood.
    for lon, lat, mood in FACES:
        x, y = px(lon, lat)
        bend = (mood - 3) * 2.2
        out.append(f'<g transform="translate({x:.1f} {y:.1f})"><circle r="10" fill="{MOOD_FILL[mood]}" '
                   'stroke="#1d1c1a" stroke-width="1.6"/><circle cx="-3.4" cy="-2.4" r="1.4" fill="#1d1c1a"/>'
                   '<circle cx="3.4" cy="-2.4" r="1.4" fill="#1d1c1a"/>'
                   f'<path d="M-4.4 3.4 Q0 {3.4 + bend:.1f} 4.4 3.4" fill="none" stroke="#1d1c1a" '
                   'stroke-width="1.6" stroke-linecap="round"/></g>')

    # Hives: the map's straw skep (web/img/map/hive.svg), drawn inline.
    skep = ('<ellipse cx="32" cy="58.5" rx="23" ry="3.5" fill="#1d1c1a" opacity=".18"/>'
            '<rect x="9" y="52" width="46" height="5" rx="2.5" fill="#7a4f00" stroke="#1d1c1a" stroke-width="2"/>'
            '<path d="M12 52 C10 34 18 10 32 8 C46 10 54 34 52 52 Z" fill="#f4c430" stroke="#1d1c1a" '
            'stroke-width="2.5" stroke-linejoin="round"/><g fill="none" stroke="#d99a00" stroke-width="2.2" '
            'stroke-linecap="round"><path d="M23.5 14.5 Q32 11.5 40.5 14.5"/><path d="M18 22 Q32 17.5 46 22"/>'
            '<path d="M14.8 30.5 Q32 25.5 49.2 30.5"/><path d="M13.2 39 Q32 34 50.8 39"/>'
            '<path d="M12.4 46.5 Q32 42 51.6 46.5"/></g><path d="M25 52 V47 a7 7 0 0 1 14 0 V52 Z" fill="#1d1c1a"/>')
    for _, lon, lat, busy, hive in SPOTS:
        if hive:
            x, y = px(lon, lat)
            s = 0.62 + 0.18 * busy
            out.append(f'<g transform="translate({x - 32 * s:.1f} {y - 50 * s:.1f}) scale({s:.2f})">{skep}</g>')

    # "Sample" tag, drawn as shapes so no font is needed: a pill with the word in simple strokes.
    out.append('<g transform="translate(18 18)"><rect width="92" height="30" rx="15" fill="#1d1c1a"/>'
               '<g fill="none" stroke="#f4c430" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" '
               'transform="translate(15 8)">'
               '<path d="M8 1 Q1 0 1 3.5 Q1 6.5 4.5 7 Q8 7.5 8 10.5 Q8 14 1 13"/>'            # S
               '<path d="M11 14 L15.5 1 L20 14 M12.7 9.5 H18.3"/>'                             # A
               '<path d="M23 14 V1 L28 8 L33 1 V14"/>'                                         # M
               '<path d="M37 14 V1 H41 Q45 1 45 4.5 Q45 8 41 8 H37"/>'                         # P
               '<path d="M49 1 V14 H55"/>'                                                     # L
               '<path d="M64 1 H58 V14 H64 M58 7.5 H63"/>'                                     # E
               '</g></g>')
    out.append("</svg>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB, {len(cells)} heat cells)")


if __name__ == "__main__":
    main()
