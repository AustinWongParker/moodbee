// What's buzzing: a world map of recent public check-ins, from GET /api/buzzing.
//
// Leaflet (web/js/vendor/leaflet, loaded as a plain script before this module: window.L) draws self-hosted
// Natural Earth outlines (web/img/map) with no tile server, so no map company sees where anyone looks.
// The server already coarsened every point; this file never sees exact places.
//
// Layers, bottom to top (map panes, so later features slot in without reordering anything):
//   "basemap" z 200   countries and states, one canvas (drawBasemap)
//   "land"    z 210   lakes, rivers and national parks   } fetched in squares only when zoomed in
//   "counties" z 220  US county lines                    } far enough (updateDetail); see
//   "roads"   z 230   highways                           } scripts/build_map_layers.py
//   "labels"  z 380   towns, airports, road numbers, parks and lakes, placed so none overlap (drawLabels)
//   "heat"    z 350   honeycomb heat map of how busy each area is (drawHeat; the server counts it)
//   markers   z 600   mood faces and number bubbles (drawPoints, rebuilt on every zoom)
//   "hives"   z 650   bee hives over places with more than 10 different users (drawHives), above the faces
// A hive stands in for its own faces until the map is zoomed in to FACES_ZOOM; then both show.
// Add-ons can `import { buzz } from "/js/pages/buzzing.js"` and use buzz.map, buzz.onPoints(fn) (called
// with the points after every load), buzz.clusterPoints(points, cellPx) and buzz.areaBounds(scope).

import { api, ApiError } from "../api.js";
import { session } from "../layout.js";
import { motionOff } from "../motion.js";
import "../title-bee.js";

const L = window.L;
const $ = (id) => document.getElementById(id);
const MOOD_WORDS = { 1: "mad", 2: "upset", 3: "neutral", 4: "happy", 5: "great" };
const SLOT_LABELS = { morning: "Morning", afternoon: "Afternoon & evening", night: "Night" };
const WORLD = [[-56, -168], [75, 180]];
const CELL_PX = 46;        // faces closer than this on screen join one number bubble
const MAX_ZOOM = 11;       // close enough to tell nearby towns apart; no streets, and points are coarse anyway
const LIST_MAX = 25;       // most check-ins listed in one bubble's popup
const FACES_ZOOM = 8;      // from this zoom a hive's own faces show around it too
const FAN_ZOOM = 7;        // from this zoom a group shows its faces, fanned out around its spot, not just a number
const FAN_MAX = 12;        // most faces fanned out from one group; past that, the newest 11 and a "+N" bubble
const FAN_CELL_PX = 170;   // fanned groups are at least this far apart on screen, so fans don't run into each other
const FAN_STEP_PX = 23;    // spacing of the faces in a fan (a sunflower pattern)
const HEAT_PX = 32;        // the smallest heat hexagon drawn is at least this many pixels across
const HEAT_STEPS = 5;      // shades in the heat map, quiet to buzzing
const CLOSE_ZOOM = 7;      // from here the viewer's own region and the heat map are paler

const errorBox = $("buzz-error");
const statusLine = $("status");
const listeners = [];
const state = { user: null, viewer: null, scope: "global", hours: 24, points: [], data: null, request: 0,
                heatOn: true };
let countries = null;      // GeoJSON FeatureCollections, once loaded
let states = null;
let pointLayer = null;

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function faceImg(point, size) {
  const img = el("img", "buzz-face");
  img.src = `/img/${point.face}.png`;
  img.alt = "";
  img.width = size;
  img.height = size;
  return img;
}

export function timeAgo(minutes) {
  if (minutes < 5) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

// --- The map ------------------------------------------------------------------------------------

// Animations off (Settings, or the device asks for less motion): the map jumps instead of gliding.
const still = motionOff();
const map = L.map("buzz-map", {
  zoomAnimation: !still,
  fadeAnimation: !still,
  markerZoomAnimation: !still,
  inertia: !still,
  attributionControl: false,   // credited under the map instead
  minZoom: 0,               // the whole world fits on a phone
  maxZoom: MAX_ZOOM,
  zoomSnap: 0.25,
  zoomDelta: 1,
  worldCopyJump: false,
  maxBounds: [[-85, -220], [85, 220]],
  maxBoundsViscosity: 0.8,
  keyboard: true,
  tapTolerance: 20,
});
map.fitBounds(WORLD);
for (const [name, z] of [["basemap", 200], ["heat", 350], ["hives", 650]]) {
  map.createPane(name).style.zIndex = String(z);
}
map.getPane("basemap").classList.add("buzz-basemap");

function featureStyle(feature, kind) {
  const v = state.viewer;
  const p = feature.properties;
  const mine = v && (kind === "country" ? p.iso === v.country_code : p.iso === v.country_code && p.name === v.region);
  if (kind === "country") {
    return { color: cssVar("--amber-600"), weight: 0.9, opacity: 0.9, fillColor: mine ? cssVar("--honey-200") : cssVar("--honey-100"),
             fillOpacity: 1 };
  }
  // Zoomed in, the viewer's region is only a little deeper, so roads and towns on it stand out.
  const close = map.getZoom() >= CLOSE_ZOOM - 0.01;
  return { color: cssVar("--amber-600"), weight: mine ? 1.6 : 0.5, opacity: mine ? 1 : 0.55,
           fillColor: cssVar("--honey-400"), fillOpacity: mine ? (close ? 0.3 : 0.75) : 0 };
}

let basemapLayers = [];

export function drawBasemap() {
  for (const layer of basemapLayers) layer.remove();
  const renderer = L.canvas({ pane: "basemap", padding: 0.3 });
  basemapLayers = [
    L.geoJSON(countries, { renderer, interactive: false, style: (f) => featureStyle(f, "country") }),
    L.geoJSON(states, { renderer, interactive: false, style: (f) => featureStyle(f, "state") }),
  ];
  for (const layer of basemapLayers) layer.addTo(map);
}

// The bounds of a feature's largest polygon: the US without Alaska's far islands, France without its
// overseas regions. Using every polygon would stretch some countries across the whole world.
function mainBounds(feature) {
  const g = feature.geometry;
  const polys = g.type === "MultiPolygon" ? g.coordinates : [g.coordinates];
  let best = null;
  let bestArea = -1;
  for (const poly of polys) {
    const ring = poly[0];
    let area = 0;
    for (let i = 0; i < ring.length - 1; i++) area += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
    area = Math.abs(area);
    if (area > bestArea) { bestArea = area; best = ring; }
  }
  return L.latLngBounds(best.map(([lon, lat]) => [lat, lon]));
}

function findFeature(collection, test) {
  return collection?.features.find((f) => test(f.properties)) || null;
}

// Where the map goes for an area. Regions missing from the outlines (most countries outside the
// biggest nine have none) fall back to a fixed zoom around the viewer.
export function areaBounds(scope) {
  const v = state.viewer;
  if (!v || scope === "global") return { bounds: L.latLngBounds(WORLD) };
  if (scope === "local") {
    const region = findFeature(states, (p) => p.iso === v.country_code && p.name === v.region);
    if (region) return { bounds: mainBounds(region) };
    return { center: [v.latitude, v.longitude], zoom: 7 };
  }
  const country = findFeature(countries, (p) => p.iso === v.country_code);
  if (country) return { bounds: mainBounds(country) };
  return { center: [v.latitude, v.longitude], zoom: 4 };
}

function moveTo(scope, animate = true) {
  animate = animate && !motionOff();
  const target = areaBounds(scope);
  const options = { animate, padding: [16, 16], maxZoom: scope === "local" ? 8 : 6 };
  if (target.bounds) map.fitBounds(target.bounds, options);
  else map.setView(target.center, target.zoom, { animate });
}

// --- Places, roads and landmarks ---------------------------------------------------------------
// Big cities come with the outlines (img/map/cities.json). Everything else is cut into squares of the
// world (img/map/tiles, see scripts/build_map_layers.py) and fetched only once the map is zoomed in far
// enough for that layer and the square is in view, so a phone on the world view loads none of it.
// Points are [name, ..., zoom, lon, lat]; shapes are [zoom, ..., parts], each part whole thousandths of a
// degree: the first point, then the step to each next one.

const DETAIL_ZOOM = 4;            // below this the map is countries and states only
const TILE_PAD = 0.25;            // fetch squares this far (share of the view) past each edge
const DETAIL_STYLE = {
  "roads-major": { pane: "roads", line: true },
  "roads-minor": { pane: "roads", line: true },
  "counties": { pane: "counties", line: true },
  "lakes-big": { pane: "land" }, "lakes-small": { pane: "land" },
  "rivers-big": { pane: "land", line: true }, "rivers-small": { pane: "land", line: true },
  "parks": { pane: "land" },
};
const COLORS = { water: "#a9c7de", waterLine: "#7fa6c4", park: "#b9d79a", parkLine: "#7fa65a", county: "#b07d00",
                 highway: "#a86a00" };

let cities = [];
let tileIndex = null;
let tileIndexLoading = null;
const tiles = new Map();          // "layer/x_y" -> { layer, groups: [{ z, layer }], labels: [...] } once loaded
const renderers = {};
let labelLayer = null;

for (const [name, z] of [["land", 210], ["counties", 220], ["roads", 230], ["labels", 380]]) {
  map.createPane(name).style.zIndex = String(z);
  if (name !== "labels") renderers[name] = L.canvas({ pane: name, padding: 0.3 });
}
map.getPane("labels").classList.add("buzz-labels");

// A layer shows from its zoom; zoom snaps to quarters, so 5.75 counts as 6 for "from zoom 6".
const shows = (z, zoom = map.getZoom()) => zoom + 0.26 >= z;

function decode(part) {
  const out = [];
  let x = 0;
  let y = 0;
  for (let i = 0; i < part.length; i += 2) {
    x += part[i];
    y += part[i + 1];
    out.push([y / 1000, x / 1000]);
  }
  return out;
}

function shapeStyle(name, kind) {
  const amber = cssVar("--amber-600");
  switch (name) {
    case "roads-major": return { color: COLORS.highway, weight: 2.4, opacity: 0.9 };
    case "roads-minor": return kind === 1 ? { color: COLORS.highway, weight: 2, opacity: 0.85 }
      : { color: amber, weight: 1.2, opacity: 0.8 };
    case "counties": return { color: COLORS.county, weight: 0.6, opacity: 0.35, fill: false };
    case "lakes-big": case "lakes-small":
      return { color: COLORS.waterLine, weight: 0.6, fillColor: COLORS.water, fillOpacity: 1 };
    case "rivers-big": case "rivers-small": return { color: COLORS.waterLine, weight: 1, opacity: 0.9 };
    default: return { color: COLORS.parkLine, weight: 0.8, opacity: 0.8, fillColor: COLORS.park, fillOpacity: 0.55 };
  }
}

// One canvas path per zoom (and road kind) in a square, rather than one per road: far fewer layers to draw.
function buildTile(name, records) {
  const style = DETAIL_STYLE[name];
  const labels = [];
  if (!style) {   // points: towns [name, z, lon, lat], airports [name, code, z, lon, lat]
    for (const r of records) {
      if (name === "towns") labels.push({ kind: "town", text: r[0], z: r[1], lat: r[3], lon: r[2] });
      else labels.push({ kind: "airport", text: r[0], code: r[1], z: r[2], lat: r[4], lon: r[3] });
    }
    return { name, groups: [], labels };
  }
  const groups = new Map();
  for (const r of records) {
    const z = r[0];
    const parts = r[r.length - 1].map(decode);
    const kind = name.startsWith("roads") ? r[1] : 0;
    const key = `${z}:${kind}`;
    if (!groups.has(key)) groups.set(key, { z, kind, parts: [] });
    groups.get(key).parts.push(...parts);
    const text = name.startsWith("roads") ? r[2] : name === "counties" ? "" : r[1];
    if (text && parts.length) {
      if (name.startsWith("roads")) {
        // A road's name sits halfway along its longest piece.
        const longest = parts.reduce((a, b) => (b.length > a.length ? b : a));
        const [lat, lon] = longest[Math.floor(longest.length / 2)];
        const major = text.startsWith("I-");
        labels.push({ kind: "road", text, z: Math.max(z, major ? 6 : 8), lat, lon, major });
      } else {
        const b = L.latLngBounds(parts[0]);
        const c = b.getCenter();
        labels.push({ kind: name === "parks" ? "park" : "water", text, z: Math.max(z + 1, name === "parks" ? 6 : 7),
                      lat: c.lat, lon: c.lng });
      }
    }
  }
  const out = [];
  for (const g of groups.values()) {
    const options = { ...shapeStyle(name, g.kind), renderer: renderers[style.pane], interactive: false,
                      smoothFactor: 1.5 };
    out.push({ z: g.z, layer: style.line ? L.polyline(g.parts, options) : L.polygon(g.parts, options) });
  }
  // Major roads draw on top of minor ones in the same square.
  out.sort((a, b) => (a.layer.options.weight || 0) - (b.layer.options.weight || 0));
  return { name, groups: out, labels };
}

async function getJSON(url) {
  const r = await fetch(url, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

function tileBox(info, key) {
  if (info.wide[key]) return info.wide[key];
  const [x, y] = key.split("_").map(Number);
  return [x * info.tile, y * info.tile, (x + 1) * info.tile, (y + 1) * info.tile];
}

function viewBox(pad = TILE_PAD) {
  const b = map.getBounds().pad(pad);
  return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
}

const overlaps = (a, b) => a[0] <= b[2] && a[2] >= b[0] && a[1] <= b[3] && a[3] >= b[1];

// Fetch the squares now in view for every layer this zoom shows, and show or hide what is loaded.
function updateDetail() {
  const zoom = map.getZoom();
  const close = zoom >= CLOSE_ZOOM - 0.01;
  if (close !== map.getContainer().classList.contains("is-close")) {
    map.getContainer().classList.toggle("is-close", close);
    drawBasemap();
  }
  if (zoom < DETAIL_ZOOM - 0.01) {
    for (const t of tiles.values()) if (t.groups) for (const g of t.groups) g.layer.remove();
    drawLabels();
    return;
  }
  if (!tileIndex) {
    tileIndexLoading ??= getJSON("/img/map/tiles/index.json")
      .then((index) => { tileIndex = index; updateDetail(); })
      .catch((err) => { console.error(err); tileIndexLoading = null; });
    drawLabels();
    return;
  }
  const view = viewBox();
  const wanted = new Set();
  for (const [name, info] of Object.entries(tileIndex)) {
    if (!shows(info.zoom, zoom)) continue;
    for (const key of info.tiles) {
      if (!overlaps(tileBox(info, key), view)) continue;
      const id = `${name}/${key}`;
      wanted.add(id);
      if (!tiles.has(id)) {
        tiles.set(id, { loading: true });
        getJSON(`/img/map/tiles/${id}.json`)
          .then((records) => { tiles.set(id, buildTile(name, records)); scheduleDetail(); })
          .catch((err) => { console.error(err); tiles.delete(id); });
      }
    }
  }
  for (const [id, t] of tiles) {
    if (!t.groups) continue;
    for (const g of t.groups) {
      const on = wanted.has(id) && shows(g.z, zoom);
      if (on && !map.hasLayer(g.layer)) g.layer.addTo(map);
      else if (!on && map.hasLayer(g.layer)) g.layer.remove();
    }
  }
  drawLabels(wanted);
}

let detailFrame = 0;
function scheduleDetail() {
  if (detailFrame) return;
  detailFrame = requestAnimationFrame(() => { detailFrame = 0; updateDetail(); });
}

// --- Labels: towns, airports, road numbers, parks and lakes, without piling up ---
// Candidates are placed best first (big cities, then towns, airports, roads, landmarks); one that would
// overlap a label already placed is left out until the map is zoomed in further.

const LABEL_ORDER = { town: 0, airport: 1, road: 2, park: 3, water: 4 };
const measure = document.createElement("canvas").getContext("2d");
const PLANE = '<svg viewBox="0 0 24 24" width="13" height="13" aria-hidden="true"><path fill="currentColor" ' +
  'd="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z"/></svg>';

function textWidth(text, font) {
  measure.font = font;
  return measure.measureText(text).width;
}

const escapeHtml = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

function labelIcon(c, zoom) {
  const font = getComputedStyle(map.getContainer()).fontFamily;
  if (c.kind === "town") {
    const big = c.z <= 4 || (c.z <= 6 && zoom >= 9);
    const size = big ? 13 : 12;
    const w = Math.ceil(textWidth(c.text, `${big ? 750 : 650} ${size}px ${font}`)) + 14;
    return { html: `<i class="buzz-label__dot"></i>${escapeHtml(c.text)}`, cls: `buzz-label buzz-label--town${big ? " is-big" : ""}`,
             w, h: 18, anchor: [5, 9] };
  }
  if (c.kind === "airport") {
    const text = zoom >= 9 ? c.text : c.code || c.text;
    const w = Math.ceil(textWidth(text, `600 11px ${font}`)) + 20;
    return { html: `${PLANE}${escapeHtml(text)}`, cls: "buzz-label buzz-label--airport", w, h: 17, anchor: [8, 8] };
  }
  if (c.kind === "road") {
    const w = Math.ceil(textWidth(c.text, `800 10px ${font}`)) + 10;
    return { html: escapeHtml(c.text), cls: `buzz-label buzz-label--road${c.major ? " is-interstate" : ""}`, w, h: 16,
             anchor: [w / 2, 8] };
  }
  const w = Math.ceil(textWidth(c.text, `italic 600 11px ${font}`)) + 6;
  return { html: escapeHtml(c.text), cls: `buzz-label buzz-label--${c.kind}`, w, h: 15, anchor: [w / 2, 7] };
}

function drawLabels(wanted = new Set()) {
  labelLayer?.remove();
  const zoom = map.getZoom();
  if (zoom < 2.99) { labelLayer = null; return; }
  const view = viewBox(0.05);
  const inView = (c) => c.lon >= view[0] && c.lon <= view[2] && c.lat >= view[1] && c.lat <= view[3];
  const candidates = cities.filter((c) => shows(c.z, zoom) && inView(c));
  for (const id of wanted) {
    const t = tiles.get(id);
    if (!t?.labels) continue;
    for (const c of t.labels) if (shows(c.z, zoom) && inView(c)) candidates.push(c);
  }
  candidates.sort((a, b) => a.z - b.z || LABEL_ORDER[a.kind] - LABEL_ORDER[b.kind]);
  const placed = [];
  const seenRoads = [];
  const markers = [];
  const size = map.getSize();
  for (const c of candidates) {
    if (markers.length >= 160) break;
    const icon = labelIcon(c, zoom);
    const p = map.latLngToContainerPoint([c.lat, c.lon]);
    const box = [p.x - icon.anchor[0] - 3, p.y - icon.anchor[1] - 3, p.x - icon.anchor[0] + icon.w + 3,
                 p.y - icon.anchor[1] + icon.h + 3];
    if (box[2] < 0 || box[0] > size.x || box[3] < 0 || box[1] > size.y) continue;
    if (placed.some((b) => b[0] < box[2] && b[2] > box[0] && b[1] < box[3] && b[3] > box[1])) continue;
    // The same road number at most once every 220 pixels.
    if (c.kind === "road" && seenRoads.some((r) => r.text === c.text && Math.hypot(r.x - p.x, r.y - p.y) < 220)) continue;
    if (c.kind === "road") seenRoads.push({ text: c.text, x: p.x, y: p.y });
    placed.push(box);
    markers.push(L.marker([c.lat, c.lon], {
      pane: "labels", interactive: false, keyboard: false,
      icon: L.divIcon({ className: icon.cls, html: icon.html, iconSize: [icon.w, icon.h], iconAnchor: icon.anchor }),
    }));
  }
  labelLayer = L.layerGroup(markers).addTo(map);
}

map.on("moveend", scheduleDetail);

async function startDetail() {
  try {
    cities = (await getJSON("/img/map/cities.json")).map(([text, z, lon, lat]) => ({ kind: "town", text, z, lat, lon }));
  } catch (err) {
    console.error(err);
  }
  scheduleDetail();
}

// --- Points -------------------------------------------------------------------------------------

// Group points that would overlap on screen at the current zoom: first a square grid of cellPx pixels,
// then groups whose centres are still closer than cellPx merge, biggest first.
// Returns [{ points, lat, lon }], lat/lon being the middle of the group.
export function clusterPoints(points, cellPx = CELL_PX) {
  const zoom = map.getZoom();
  const grid = new Map();
  for (const point of points) {
    const xy = map.project([point.lat, point.lon], zoom);
    const key = `${Math.floor(xy.x / cellPx)}:${Math.floor(xy.y / cellPx)}`;
    let cell = grid.get(key);
    if (!cell) grid.set(key, (cell = { points: [], x: 0, y: 0 }));
    cell.points.push(point);
    cell.x += xy.x;
    cell.y += xy.y;
  }
  // A merge moves a group's centre, which can bring it near another, so repeat until nothing merges.
  let merged = [...grid.values()];
  for (let pass = 0, changed = true; changed && pass < 8; pass++) {
    changed = false;
    const cells = merged.sort((a, b) => b.points.length - a.points.length);
    merged = [];
    for (const cell of cells) {
      const cx = cell.x / cell.points.length;
      const cy = cell.y / cell.points.length;
      const near = merged.find((m) => Math.hypot(m.x / m.points.length - cx, m.y / m.points.length - cy) < cellPx);
      if (near) {
        near.points.push(...cell.points);
        near.x += cell.x;
        near.y += cell.y;
        changed = true;
      } else {
        merged.push(cell);
      }
    }
  }
  return merged.map((c) => {
    const centre = map.unproject([c.x / c.points.length, c.y / c.points.length], zoom);
    return { points: c.points, lat: centre.lat, lon: centre.lng };
  });
}

function averageMood(points) {
  return Math.round(points.reduce((sum, p) => sum + p.mood, 0) / points.length);
}

function pointLabel(p) {
  return `${MOOD_WORDS[p.mood]}, ${p.place}, ${timeAgo(p.minutes_ago)}`;
}

function checkInCard(p, size = 48, withPlace = true) {
  const card = el("div", "buzz-pop");
  card.append(faceImg(p, size));
  const text = el("div", "buzz-pop__text");
  const head = el("p", "buzz-pop__mood", `Feeling ${MOOD_WORDS[p.mood]}`);
  if (p.simulated) head.append(el("span", "buzz-pop__sim", "simulated"));
  text.append(head);
  text.append(el("p", p.note ? "buzz-pop__note" : "buzz-pop__note buzz-pop__note--empty", p.note || "No note"));
  text.append(el("p", "buzz-pop__meta", `${SLOT_LABELS[p.slot] || p.slot} · ${timeAgo(p.minutes_ago)}`));
  if (withPlace) text.append(el("p", "buzz-pop__place", `Near ${p.place}`));
  card.append(text);
  return card;
}

function clusterList(cell) {
  const box = el("div", "buzz-list");
  box.append(el("p", "buzz-list__head", `${plural(cell.points.length, "busy bee")} around here`));
  const list = el("ul", "buzz-list__items");
  for (const p of cell.points.slice(0, LIST_MAX)) {
    const li = el("li");
    li.append(checkInCard(p, 36));
    list.append(li);
  }
  box.append(list);
  if (cell.points.length > LIST_MAX) {
    box.append(el("p", "buzz-list__more", `and ${cell.points.length - LIST_MAX} more`));
  }
  return box;
}

function label(marker, text) {
  marker.on("add", () => {
    const node = marker.getElement();
    node?.setAttribute("aria-label", text);
    node?.setAttribute("role", "button");
  });
}

function singleMarker(p) {
  const icon = L.divIcon({
    className: `buzz-pin${p.simulated ? " buzz-pin--sim" : ""}`,
    html: `<img src="/img/${p.face}.png" alt="" width="30" height="30">`,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
    popupAnchor: [0, -14],
  });
  const marker = L.marker([p.lat, p.lon], { icon, keyboard: true, riseOnHover: true });
  label(marker, pointLabel(p));
  marker.bindPopup(() => checkInCard(p), { className: "buzz-popup", maxWidth: 280, minWidth: 220 });
  return marker;
}

function clusterMarker(cell, shown = null) {
  const n = cell.points.length;
  const size = n < 10 ? 34 : n < 50 ? 42 : 50;
  const text = shown === null ? (n > 999 ? "999+" : String(n)) : `+${n - shown > 999 ? "999" : n - shown}`;
  const icon = L.divIcon({
    className: `buzz-cell buzz-cell--m${averageMood(cell.points)}`,
    html: `<span>${text}</span>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
  const marker = L.marker([cell.lat, cell.lon], { icon, keyboard: true, riseOnHover: true });
  label(marker, `${plural(n, "check-in")} here, mostly ${MOOD_WORDS[averageMood(cell.points)]}. Open to zoom in.`);
  marker.on("click", () => {
    const bounds = L.latLngBounds(cell.points.map((p) => [p.lat, p.lon]));
    const nextZoom = Math.min(map.getBoundsZoom(bounds.pad(0.3)), MAX_ZOOM);
    if (map.getZoom() < MAX_ZOOM - 0.01 && nextZoom > map.getZoom() + 0.5) {
      map.fitBounds(bounds.pad(0.3), { maxZoom: MAX_ZOOM });
    } else {
      // Already close (or every point sits in one spot): list them instead.
      L.popup({ className: "buzz-popup", maxWidth: 300, minWidth: 240, maxHeight: 320 })
        .setLatLng([cell.lat, cell.lon]).setContent(clusterList(cell)).openOn(map);
    }
  });
  return marker;
}

// Points are placed on a 0.1-degree grid with a little jitter. Zoomed in close, faces in the same grid
// square would spread out and look like exact spots, so groups are never smaller than one square.
function privacyCellPx() {
  const c = map.getCenter();
  const a = map.project([c.lat, c.lng]);
  const b = map.project([c.lat + 0.1, c.lng]);
  return Math.max(CELL_PX, Math.abs(a.y - b.y));
}

// Zoomed in, a group shows its faces instead of only a number: laid out in a sunflower around the group's
// spot, newest in the middle. Where a face sits in the fan says nothing about where that person is (the
// order is by time), so this is no more exact than the group itself. A big group keeps a "+N" bubble in the
// middle for the rest; clicking it still lists them all.
function fanMarkers(cell) {
  const zoom = map.getZoom();
  const centre = map.project([cell.lat, cell.lon], zoom);
  const newest = [...cell.points].sort((a, b) => a.minutes_ago - b.minutes_ago);
  const overflow = newest.length > FAN_MAX;
  const faces = overflow ? newest.slice(0, FAN_MAX - 1) : newest;
  const markers = [];
  const golden = Math.PI * (3 - Math.sqrt(5));
  faces.forEach((p, i) => {
    const k = i + (overflow ? 1 : 0);  // slot 0 (the middle) is the bubble's when there is one
    const r = k === 0 ? 0 : FAN_STEP_PX * Math.sqrt(k + 0.6);
    const at = map.unproject([centre.x + r * Math.cos(k * golden), centre.y + r * Math.sin(k * golden)], zoom);
    markers.push(singleMarker({ ...p, lat: at.lat, lon: at.lng }));
  });
  if (overflow) markers.push(clusterMarker(cell, faces.length));
  return markers;
}

export function drawPoints(points = state.points) {
  pointLayer?.remove();
  // Far out, a hive stands in for its own faces.
  if (map.getZoom() < FACES_ZOOM - 0.01) points = points.filter((p) => p.hive === null || p.hive === undefined);
  const fan = map.getZoom() >= FAN_ZOOM - 0.01;
  const cells = clusterPoints(points, fan ? Math.max(FAN_CELL_PX, privacyCellPx()) : privacyCellPx());
  pointLayer = L.layerGroup(cells.flatMap((cell) =>
    cell.points.length === 1 ? [singleMarker(cell.points[0])] : fan ? fanMarkers(cell) : [clusterMarker(cell)]));
  pointLayer.addTo(map);
}

// The heat legend steps aside while a popup is open, so it never covers one on a small map.
map.on("popupopen", () => map.getContainer().classList.add("has-popup"));
map.on("popupclose", () => map.getContainer().classList.remove("has-popup"));

map.on("zoomend", () => {
  drawPoints();
  drawHeat();
});

// --- Heat: how busy each area is ---------------------------------------------------------------
// The server sends honeycomb cells at a few sizes (only cells with at least 3 different bees);
// this draws the smallest size that is still HEAT_PX across at this zoom, shaded by check-ins.

const heatRenderer = L.svg({ pane: "heat", padding: 0.5 });
let heatLayer = null;

export function heatLevel(levels, zoom = map.getZoom()) {
  if (!levels?.length) return null;
  const pxPerDegree = (256 * 2 ** zoom) / 360;
  return levels.find((l) => l.size * pxPerDegree >= HEAT_PX) || levels[levels.length - 1];
}

export function heatStep(checkins, busiest) {
  if (!busiest) return 1;
  return Math.max(1, Math.min(HEAT_STEPS, Math.ceil(HEAT_STEPS * Math.sqrt(checkins / busiest))));
}

export function drawHeat() {
  heatLayer?.remove();
  heatLayer = null;
  const level = heatLevel(state.data?.heat?.levels);
  if (!state.heatOn || !level) return;
  const busiest = Math.max(0, ...level.cells.map((c) => c.checkins));
  heatLayer = L.layerGroup(level.cells.map((cell) => L.polygon(cell.ring, {
    renderer: heatRenderer,
    interactive: false,
    className: `buzz-heat buzz-heat--${heatStep(cell.checkins, busiest)}`,
    weight: 1,
  }))).addTo(map);
}

const HeatControl = L.Control.extend({
  options: { position: "bottomleft" },
  onAdd() {
    const box = el("div", "buzz-heatctl leaflet-control");
    const toggle = el("label", "buzz-heatctl__toggle");
    const input = el("input");
    input.type = "checkbox";
    input.id = "heat-toggle";
    input.checked = state.heatOn;
    toggle.append(input, el("span", "", "How busy is it?"));
    const key = el("div", "buzz-heatctl__key");
    key.setAttribute("aria-hidden", "true");
    key.append(el("span", "", "quiet"));
    for (let i = 1; i <= HEAT_STEPS; i++) key.append(el("i", `buzz-heat-swatch buzz-heat-swatch--${i}`));
    key.append(el("span", "", "buzzing"));
    const note = el("p", "buzz-heatctl__note", "Shaded by shared check-ins. Areas with at least 3 bees.");
    box.append(toggle, key, note);
    input.addEventListener("change", () => {
      state.heatOn = input.checked;
      box.classList.toggle("is-off", !state.heatOn);
      drawHeat();
    });
    L.DomEvent.disableClickPropagation(box);
    L.DomEvent.disableScrollPropagation(box);
    return box;
  },
});
new HeatControl().addTo(map);

// --- Hives: places with more than 10 different bees --------------------------------------------

let hiveLayer = null;

function moodMix(hive) {
  const total = Object.values(hive.mix).reduce((a, b) => a + b, 0) || 1;
  const wrap = el("div", "buzz-mix");
  const bar = el("div", "buzz-mix__bar");
  const words = [];
  const key = el("ul", "buzz-mix__key");
  for (const mood of [5, 4, 3, 2, 1]) {
    const n = hive.mix[mood] || 0;
    if (n) {
      const seg = el("span", `buzz-mix__seg buzz-mix__seg--${mood}`);
      seg.style.flexGrow = String(n);
      bar.append(seg);
    }
    words.push(`${n} ${MOOD_WORDS[mood]}`);
    const li = el("li");
    li.append(faceImg({ face: `${MOOD_WORDS[mood]}${mood}` }, 22), el("span", "", `${Math.round((100 * n) / total)}%`));
    key.append(li);
  }
  bar.setAttribute("role", "img");
  bar.setAttribute("aria-label", `Mood mix: ${words.join(", ")}`);
  key.setAttribute("aria-hidden", "true");
  wrap.append(bar, key);
  return wrap;
}

function hiveCard(hive) {
  const box = el("div", "buzz-hivepop");
  const head = el("div", "buzz-hivepop__head");
  const icon = el("img", "buzz-hivepop__icon");
  icon.src = "/img/map/hive.svg";
  icon.alt = "";
  icon.width = 44;
  icon.height = 44;
  const title = el("div");
  title.append(el("p", "buzz-hivepop__title", `${hive.place} hive`));
  title.append(el("p", "buzz-hivepop__bees", `${plural(hive.bees, "busy bee")} buzzing here`));
  head.append(icon, title);
  box.append(head);

  const avg = el("div", "buzz-hivepop__avg");
  avg.append(faceImg(hive, 40));
  const avgText = el("p");
  avgText.append("Average mood ", el("b", "", MOOD_WORDS[Math.round(hive.mood)]));
  avgText.append(el("span", "buzz-hivepop__muted", ` ${hive.mood.toFixed(1)} of 5 · ${plural(hive.checkins, "check-in")}`));
  avg.append(avgText);
  box.append(avg);
  box.append(moodMix(hive));

  if (hive.notes.length) {
    box.append(el("p", "buzz-hivepop__sub", "Latest notes"));
    const list = el("ul", "buzz-list__items");
    for (const n of hive.notes) {
      const li = el("li");
      li.append(checkInCard(n, 32, false));
      list.append(li);
    }
    box.append(list);
  }
  if (hive.simulated_bees) {
    box.append(el("p", "buzz-hivepop__muted buzz-hivepop__sim",
      `${plural(hive.simulated_bees, "of these bees is simulated", "of these bees are simulated")} (test data).`));
  }
  if (map.getZoom() < FACES_ZOOM - 0.01) {
    const more = el("button", "btn btn--honey buzz-hivepop__more", "See every bee");
    more.type = "button";
    more.addEventListener("click", () => {
      map.closePopup();
      map.setView([hive.lat, hive.lon], FACES_ZOOM, { animate: !motionOff() });
    });
    box.append(more);
  }
  return box;
}

function hiveMarker(hive) {
  const size = hive.bees < 25 ? 46 : hive.bees < 60 ? 54 : 62;
  const icon = L.divIcon({
    className: "buzz-hive",
    html: `<span class="buzz-hive__bee"></span><span class="buzz-hive__bee"></span>` +
      `<img src="/img/map/hive.svg" alt="" width="${size}" height="${size}">` +
      `<b class="buzz-hive__count">${hive.bees > 999 ? "999+" : hive.bees}</b>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size * 0.9],
    popupAnchor: [0, -size * 0.8],
  });
  const marker = L.marker([hive.lat, hive.lon], { icon, pane: "hives", keyboard: true, riseOnHover: true,
                                                   zIndexOffset: 1000 });
  label(marker, `${hive.place} hive: ${plural(hive.bees, "busy bee")}, mostly ${MOOD_WORDS[Math.round(hive.mood)]}. ` +
    "Open the hive.");
  // Sized to the map, so the whole hive fits on a phone.
  const { x: width, y: height } = map.getSize();
  const popupWidth = Math.max(200, Math.min(320, width - 72));  // the popup adds about 36px around this
  marker.bindPopup(() => hiveCard(hive), {
    className: "buzz-popup buzz-popup--hive", maxWidth: popupWidth, minWidth: Math.min(260, popupWidth),
    maxHeight: Math.max(220, Math.min(420, height - 90)), autoPanPadding: [12, 12],
  });
  marker.on("popupopen", () => {
    const node = marker.getElement();
    node?.classList.remove("is-open");
    void node?.offsetWidth;  // restart the animation
    node?.classList.add("is-open");
    node?.setAttribute("aria-expanded", "true");
  });
  marker.on("popupclose", () => {
    marker.getElement()?.classList.remove("is-open");
    marker.getElement()?.setAttribute("aria-expanded", "false");
  });
  return marker;
}

export function drawHives(hives = state.data?.hives || []) {
  hiveLayer?.remove();
  hiveLayer = L.layerGroup(hives.map(hiveMarker)).addTo(map);
}

// --- Loading ------------------------------------------------------------------------------------

function where(scope) {
  const v = state.viewer;
  if (scope === "local" && v?.region) return v.region;
  if (scope === "country" && v?.country_name) return v.country_name;
  return "the world";
}

function showSummary(data) {
  const n = data.points.length;
  const span = data.hours === 24 ? "the last 24 hours" : "the last 7 days";
  const place = where(data.scope);
  let text = n
    ? `${plural(data.total, "busy bee check-in", "busy bee check-ins")} across ${place} in ${span}.`
    : `It's quiet across ${place}: no shared check-ins in ${span}.`;
  if (data.capped) text += ` Showing the latest ${data.points.length.toLocaleString()}.`;
  const hives = data.hives || [];
  if (hives.length) {
    const names = hives.slice(0, 3).map((h) => h.place).join("; ");
    text += ` ${plural(hives.length, "hive")}: ${names}${hives.length > 3 ? " and more" : ""}.`;
  }
  $("buzz-summary").textContent = text;
  const sim = $("buzz-sim");
  sim.hidden = !data.simulated;
  sim.textContent = data.simulated
    ? `${plural(data.simulated, "of these is a simulated bee", "of these are simulated bees")} (test data, not real people).`
    : "";
  statusLine.textContent = text;
}

async function loadPoints() {
  const ticket = ++state.request;
  errorBox.textContent = "";
  $("buzz-loading").hidden = false;
  try {
    const data = await api.get(`/buzzing?scope=${state.scope}&hours=${state.hours}`);
    if (ticket !== state.request) return; // a newer choice is already loading
    state.data = data;
    state.points = data.points;
    map.closePopup();
    drawPoints();
    drawHeat();
    drawHives();
    showSummary(data);
    for (const fn of listeners) fn(data.points, data);
  } catch (err) {
    if (ticket !== state.request) return;
    errorBox.textContent = err instanceof ApiError ? err.message : "Couldn't load the map. Try again.";
    console.error(err);
  } finally {
    if (ticket === state.request) $("buzz-loading").hidden = true;
  }
}

function setUpControls() {
  const v = state.viewer;
  const scopes = document.querySelectorAll('input[name="scope"]');
  for (const input of scopes) {
    const off = (input.value === "local" && !(v?.region && v?.country_code)) || (input.value === "country" && !v?.country_code);
    input.disabled = off;
    input.closest("label").classList.toggle("is-disabled", off);
    input.checked = input.value === state.scope;
    input.addEventListener("change", () => {
      if (!input.checked) return;
      state.scope = input.value;
      moveTo(state.scope);
      loadPoints();
    });
  }
  for (const input of document.querySelectorAll('input[name="hours"]')) {
    input.addEventListener("change", () => {
      if (!input.checked) return;
      state.hours = Number(input.value);
      loadPoints();
    });
  }
  $("buzz-noarea").hidden = Boolean(v);
}

async function loadOutlines() {
  const get = async (url) => {
    const r = await fetch(url, { credentials: "same-origin" });
    if (!r.ok) throw new Error(`${url}: ${r.status}`);
    return r.json();
  };
  [countries, states] = await Promise.all([get("/img/map/countries.geojson"), get("/img/map/states.geojson")]);
}

async function start() {
  state.user = await session;
  const loc = state.user?.location;
  state.viewer = loc && loc.latitude !== null
    ? { latitude: loc.latitude, longitude: loc.longitude, region: loc.region, country_code: loc.country_code,
        country_name: loc.country_name }
    : null;
  // Someone with an area starts on their country, with their region picked out; everyone else on the world.
  state.scope = state.viewer?.country_code ? "country" : "global";
  setUpControls();
  const points = loadPoints();
  try {
    await loadOutlines();
    drawBasemap();
    startDetail();
  } catch (err) {
    console.error(err);
    errorBox.textContent = "Couldn't load the map outlines. The faces are still in the right places.";
  }
  moveTo(state.scope, false);
  await points;
}

export const buzz = {
  map,
  state,
  onPoints: (fn) => listeners.push(fn),
  clusterPoints,
  areaBounds,
  drawPoints,
  drawHeat,
  drawHives,
  reload: loadPoints,
};

start();
