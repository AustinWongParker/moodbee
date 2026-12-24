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

Leaflet itself is in `web/js/vendor/leaflet/` (1.9.4 from npm, BSD-2-Clause, licence file beside it).

`hive.svg`: the hive marker on What's buzzing, a straw skep drawn for moodbee (no outside source), bee palette.
