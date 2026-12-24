// What's buzzing: a world map of recent public check-ins, from GET /api/buzzing.
//
// Leaflet (web/js/vendor/leaflet, loaded as a plain script before this module: window.L) draws self-hosted
// Natural Earth outlines (web/img/map) with no tile server, so no map company sees where anyone looks.
// The server already coarsened every point; this file never sees exact places.
//
// Layers, bottom to top (map panes, so later features slot in without reordering anything):
//   "basemap" z 200   countries and states, one canvas (drawBasemap)
//   "heat"    z 350   empty: for a heat map layer
//   "hives"   z 450   empty: for hive markers over busy areas
//   markers   z 600   mood faces and number bubbles (drawPoints, rebuilt on every zoom)
// Add-ons can `import { buzz } from "/js/pages/buzzing.js"` and use buzz.map, buzz.onPoints(fn) (called
// with the points after every load), buzz.clusterPoints(points, cellPx) and buzz.areaBounds(scope).

import { api, ApiError } from "../api.js";
import { session } from "../layout.js";

const L = window.L;
const $ = (id) => document.getElementById(id);
const MOOD_WORDS = { 1: "mad", 2: "upset", 3: "neutral", 4: "happy", 5: "great" };
const SLOT_LABELS = { morning: "Morning", afternoon: "Afternoon & evening", night: "Night" };
const WORLD = [[-56, -168], [75, 180]];
const CELL_PX = 46;        // faces closer than this on screen join one number bubble
const MAX_ZOOM = 9;        // the outlines are too rough to go closer, and points are coarse anyway
const LIST_MAX = 25;       // most check-ins listed in one bubble's popup

const errorBox = $("buzz-error");
const statusLine = $("status");
const listeners = [];
const state = { user: null, viewer: null, scope: "global", hours: 24, points: [], data: null, request: 0 };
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

const map = L.map("buzz-map", {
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
for (const [name, z] of [["basemap", 200], ["heat", 350], ["hives", 450]]) {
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
  return { color: cssVar("--amber-600"), weight: mine ? 1.6 : 0.5, opacity: mine ? 1 : 0.55,
           fillColor: cssVar("--honey-400"), fillOpacity: mine ? 0.75 : 0 };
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
  const target = areaBounds(scope);
  const options = { animate, padding: [16, 16], maxZoom: scope === "local" ? 8 : 6 };
  if (target.bounds) map.fitBounds(target.bounds, options);
  else map.setView(target.center, target.zoom, { animate });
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

function checkInCard(p, size = 48) {
  const card = el("div", "buzz-pop");
  card.append(faceImg(p, size));
  const text = el("div", "buzz-pop__text");
  const head = el("p", "buzz-pop__mood", `Feeling ${MOOD_WORDS[p.mood]}`);
  if (p.simulated) head.append(el("span", "buzz-pop__sim", "simulated"));
  text.append(head);
  text.append(el("p", p.note ? "buzz-pop__note" : "buzz-pop__note buzz-pop__note--empty", p.note || "No note"));
  text.append(el("p", "buzz-pop__meta", `${SLOT_LABELS[p.slot] || p.slot} · ${timeAgo(p.minutes_ago)}`));
  text.append(el("p", "buzz-pop__place", `Near ${p.place}`));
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

function clusterMarker(cell) {
  const n = cell.points.length;
  const size = n < 10 ? 34 : n < 50 ? 42 : 50;
  const icon = L.divIcon({
    className: `buzz-cell buzz-cell--m${averageMood(cell.points)}`,
    html: `<span>${n > 999 ? "999+" : n}</span>`,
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

export function drawPoints(points = state.points) {
  pointLayer?.remove();
  pointLayer = L.layerGroup(clusterPoints(points).map((cell) =>
    cell.points.length === 1 ? singleMarker(cell.points[0]) : clusterMarker(cell)));
  pointLayer.addTo(map);
}

map.on("zoomend", () => drawPoints());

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
  reload: loadPoints,
};

start();
