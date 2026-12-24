# Map outlines for What's buzzing

Served by moodbee itself (no tile server), drawn by Leaflet in `web/js/pages/buzzing.js`.

| File | What | Source |
|---|---|---|
| `countries.geojson` | Every country, 1:50m | Natural Earth `ne_50m_admin_0_countries` |
| `states.geojson` | States and provinces of the US, Canada, Brazil, Australia, India, China, Russia, Indonesia and South Africa, 1:50m | Natural Earth `ne_50m_admin_1_states_provinces_lakes` |

- Downloaded 2026-12-23 from the Natural Earth GitHub repository,
  https://github.com/nvkelso/natural-earth-vector (folder `geojson/`), the data behind https://www.naturalearthdata.com.
- Licence: public domain. "Made with Natural Earth. Free vector and raster map data @ naturalearthdata.com."
  See https://www.naturalearthdata.com/about/terms-of-use/.
- Shrunk for the web: only `name` and `iso` (ISO 3166-1 alpha-2) kept as properties, simplified with
  Douglas-Peucker at 0.03°, coordinates rounded to 2 decimals, rings smaller than 0.002 square degrees dropped.
  From 3.1 MB + 2.4 MB to about 0.64 MB + 0.55 MB.
- `iso` for countries is Natural Earth's `ISO_A2_EH` (it has codes for France and Norway, where `ISO_A2` is -99).

## Places, roads and landmarks (zoomed in)

Built by `scripts/build_map_layers.py` (standard library only; run it on a folder of the raw downloads below,
which are never committed). Shown from about state zoom down to town level (zoom 11), never streets.

| File | What | Source |
|---|---|---|
| `cities.json` | Big cities (shown from the world/country view), loaded with the outlines | as `towns` |
| `tiles/towns/` | Towns: outside the US every Natural Earth populated place; in the US every incorporated place with 10,000 people or more (Round Rock, San Marcos...) | Natural Earth `ne_10m_populated_places`; US Census Bureau `2023_Gaz_place_national` (gazetteer: where) and `sub-est2023` (2023 city population estimates: how big) |
| `tiles/roads-major/`, `tiles/roads-minor/` | Major highways (and beltways, bypasses, main roads) and secondary highways; ferries, tracks and unclassified roads dropped. US interstate and US-highway numbers kept as "I-35", "US 183" | Natural Earth `ne_10m_roads` |
| `tiles/counties/` | US county outlines | US Census Bureau cartographic boundary file `cb_2023_us_county_5m` (shapefile) |
| `tiles/lakes-big/`, `tiles/lakes-small/` | Lakes and reservoirs (Lake Travis, Lake Buchanan...) | Natural Earth `ne_10m_lakes` and `ne_10m_lakes_north_america` |
| `tiles/rivers-big/`, `tiles/rivers-small/` | Rivers | Natural Earth `ne_10m_rivers_lake_centerlines` |
| `tiles/parks/` | US national parks, monuments, preserves and recreation areas | Natural Earth `ne_10m_parks_and_protected_lands_area` |
| `tiles/airports/` | Major and mid-size commercial airports, with their IATA code | Natural Earth `ne_10m_airports` |

- Downloaded 2026-12-23. Natural Earth from https://github.com/nvkelso/natural-earth-vector (folder `geojson/`).
  Census files from https://www2.census.gov: `geo/tiger/GENZ2023/shp/cb_2023_us_county_5m.zip`,
  `geo/docs/maps-data/data/gazetteer/2023_Gazetteer/2023_Gaz_place_national.zip` and
  `programs-surveys/popest/datasets/2020-2023/cities/totals/sub-est2023.csv`.
- Licence: all public domain. Natural Earth as above; US Census Bureau data is a work of the US government
  (not copyrighted, 17 U.S.C. 105). Credited under the map.
- Shrunk for the web: only a name, a first zoom (from Natural Earth's `min_zoom`/`MIN_ZOOM`, or for US towns from
  population: 1 million at zoom 4 down to 10,000 at zoom 9), a road kind and road number kept. Lines and shapes
  simplified with Douglas-Peucker at 0.003° and stored as whole thousandths of a degree, each point as the step
  from the one before; specks under 0.00002 square degrees (counties), 0.00005 (lakes) and 0.0005 (parks)
  dropped. Points rounded to 0.01°. From about 95 MB of downloads to 19 KB (`cities.json`), 40 KB
  (`tiles/index.json`) and 5.3 MB of tiles in all.
- Tiles: each layer is cut into squares of 5°, 10° or 20° by where each shape's middle is; `tiles/index.json`
  lists each layer's first zoom, its squares and the full extent of any square whose shapes reach further.
  The page fetches a square only when that layer shows at the current zoom and the square is in view, so
  Texas at state zoom is about 70 KB (phone) to 110 KB (desktop), and zooming in to Austin about 100 KB
  more. Not precached on phones (`app/pwa.py` skips `img/map/`).

Leaflet itself is in `web/js/vendor/leaflet/` (1.9.4 from npm, BSD-2-Clause, licence file beside it).

`hive.svg`: the hive marker on What's buzzing, a straw skep drawn for moodbee (no outside source), bee palette.
