// Insights page: charts drawn by hand in SVG/HTML (no chart library, no CDN), from GET /api/insights.
import { api } from "../api.js";
import { session } from "../layout.js";
import { bothTemps, toF } from "../temps.js";
import "../title-bee.js";
import { smoothPath } from "../smooth-path.js";
import { averageBand, averageWithFace } from "../mood-scale.js";

await session;

const SVG = "http://www.w3.org/2000/svg";
const FACES = { 1: "mad1", 2: "upset2", 3: "neutral3", 4: "happy4", 5: "great5" };
const MOOD_WORDS = { 1: "mad", 2: "upset", 3: "neutral", 4: "happy", 5: "great" };
// Colours: daily average in charcoal; the three times of day use a colour-blind-safe trio.
const SERIES = [
  { key: "average", label: "Daily average", color: "#c48a00" },
  { key: "morning", label: "Morning", color: "#f47230" },
  { key: "afternoon", label: "Afternoon", color: "#00b894" },
  { key: "night", label: "Night", color: "#257de0" },
];
const HONEY = "#c48a00";
const BLUE = "#257de0";
const CONDITION_LABELS = { sunny: "Sunny", cloudy: "Cloudy", rainy: "Rainy" };

const $ = (id) => document.getElementById(id);
const errorBox = $("ins-error");
const status = $("status");
let data = null;
let visible = { average: true, morning: false, afternoon: false, night: false };

// --- Small helpers ------------------------------------------------------------------------------

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function svgEl(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

const fmt1 = (v) => (v === null || v === undefined ? "–" : v.toFixed(1));
const signed = (v) => (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(v).toFixed(1);
const parseDay = (s) => new Date(`${s}T12:00:00`);
const dayLabel = (s, opts = { day: "numeric", month: "short" }) => parseDay(s).toLocaleDateString(undefined, opts);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// An average with its band's face, or a dash when there is none (tables and dot plots).
const avgOrDash = (v) => (v === null || v === undefined ? "–" : averageWithFace(v));
const td = (content) => { const cell = el("td"); cell.append(content); return cell; };

function face(mood, size = 20) {
  const img = el("img", "ins-face");
  img.src = `/img/${FACES[mood]}.png`;
  img.alt = "";
  img.width = size;
  img.height = size;
  return img;
}

// A tooltip shared by the SVG charts: positioned inside the chart box.
function tooltip(box) {
  const tip = el("div", "chart__tip");
  tip.hidden = true;
  box.append(tip);
  return {
    show(x, y, nodes) {
      tip.replaceChildren(...nodes);
      tip.hidden = false;
      const w = tip.offsetWidth;
      const left = Math.min(Math.max(x - w / 2, 0), box.clientWidth - w);
      tip.style.left = `${left}px`;
      tip.style.top = `${Math.max(y - tip.offsetHeight - 12, 0)}px`;
    },
    hide() { tip.hidden = true; },
  };
}

function tipLine(color, label, value) {
  const row = el("div", "chart__tip-row");
  if (color) {
    const key = el("span", "key");
    key.style.background = color;
    row.append(key);
  }
  row.append(el("span", "", label), el("strong", "", value));
  return row;
}

// "in the last 60 days", or "from 3 Jan to 14 Feb" for a custom range.
function rangeText(r) {
  if (!r.custom) return `in the last ${r.days} days`;
  const opts = { day: "numeric", month: "short", year: "numeric" };
  return `from ${dayLabel(r.start, opts)} to ${r.end === r.today ? "today" : dayLabel(r.end, opts)}`;
}

// --- Summary tiles ------------------------------------------------------------------------------

function renderTiles() {
  const t = data.totals;
  const slots = data.slots.filter((s) => s.count > 0).sort((a, b) => b.average - a.average);
  const tiles = [
    ["Days logged", String(t.days), `${plural(t.entries, "check-in")} ${rangeText(data.range)}`],
    ["Average mood", avgOrDash(t.average), t.average ? `about ${averageBand(t.average).word}` : ""],
    ["Best time of day", slots.length > 1 ? slots[0].slot.replace(/^./, (c) => c.toUpperCase()) : "–",
      slots.length > 1 ? ["average ", averageWithFace(slots[0].average)] : "check in at different times to see"],
  ];
  $("ins-tiles").replaceChildren(...tiles.map(([label, value, note]) => {
    const tile = el("div", "card ins-tile");
    const v = el("p", "ins-tile__value");
    const n = el("p", "ins-tile__note");
    v.append(value);
    n.append(...[].concat(note));
    tile.append(el("p", "ins-tile__label", label), v, n);
    return tile;
  }));
}

// --- Mood over time (line chart) ----------------------------------------------------------------

function renderLegend() {
  const legend = $("trend-legend");
  legend.replaceChildren(...SERIES.map((s) => {
    const label = el("label", "ins-legend__item");
    const box = el("input");
    box.type = "checkbox";
    box.checked = visible[s.key];
    box.addEventListener("change", () => {
      visible[s.key] = box.checked;
      renderTrend();
    });
    const key = el("span", `ins-legend__key${s.key === "average" ? " ins-legend__key--thick" : ""}`);
    key.style.background = s.color;
    label.append(box, key, el("span", "", s.label));
    return label;
  }));
}

function renderTrend() {
  const box = $("trend-chart");
  box.replaceChildren();
  const width = box.clientWidth || 600;
  const height = width < 500 ? 220 : 260;
  const narrow = width < 500;
  const m = { top: 12, right: 14, bottom: 28, left: narrow ? 34 : 86 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;
  const start = parseDay(data.range.start).getTime();
  const end = parseDay(data.range.end).getTime();
  const x = (s) => m.left + ((parseDay(s).getTime() - start) / Math.max(end - start, 1)) * iw;
  const y = (v) => m.top + ((5 - v) / 4) * ih;

  renderTrendSummary();
  const svg = svgEl("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": `Line chart of mood from ${dayLabel(data.range.start)} to ${dayLabel(data.range.end)}. The table below has the values.` });
  // Soft bands: the top of the chart (happy to great) is green, the bottom (mad to upset) red.
  const bands = [[4, 5, "#78bc4f"], [3, 4, "#c3d842"], [2, 3, "#ffba31"], [1, 2, "#ef642d"]];
  for (const [lo, hi, color] of bands) {
    svg.append(svgEl("rect", { x: m.left, width: iw, y: y(hi), height: y(lo) - y(hi), fill: color, opacity: 0.08 }));
  }
  for (let v = 1; v <= 5; v++) {
    svg.append(svgEl("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: "chart__grid" }));
    svg.append(svgEl("image", { href: `/img/${FACES[v]}.png`, x: 4, y: y(v) - 10, width: 20, height: 20 }));
    if (!narrow) {
      const word = svgEl("text", { x: 30, y: y(v) + 4, class: "chart__tick chart__mood" });
      word.textContent = MOOD_WORDS[v];
      svg.append(word);
    }
  }
  // Date ticks
  const ticks = width < 500 ? 3 : 5;
  for (let i = 0; i <= ticks; i++) {
    const t = new Date(start + ((end - start) * i) / ticks);
    const label = t.toLocaleDateString(undefined, data.range.days > 180 ? { month: "short", year: "2-digit" } : { day: "numeric", month: "short" });
    const tx = m.left + (iw * i) / ticks;
    const text = svgEl("text", { x: tx, y: height - 8, class: "chart__tick",
      "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" });
    text.textContent = label;
    svg.append(text);
  }

  // One smooth line per series, joining across days with no check-in. The daily average is thicker, on top,
  // with a small dot on each day it has.
  for (const s of [...SERIES].reverse()) {
    if (!visible[s.key]) continue;
    const pts = data.series.filter((d) => d[s.key] !== null && d[s.key] !== undefined)
      .map((d) => [x(d.date), y(d[s.key])]);
    const main = s.key === "average";
    if (pts.length > 1) {
      svg.append(svgEl("path", { d: smoothPath(pts), fill: "none", stroke: s.color, "stroke-width": main ? 3 : 1.75,
        "stroke-linejoin": "round", "stroke-linecap": "round", opacity: main ? 1 : 0.75 }));
    }
    if (main || pts.length === 1) {
      for (const [cx, cy] of pts) svg.append(svgEl("circle", { cx, cy, r: main ? 2.5 : 3, fill: s.color }));
    }
  }

  // Hover: crosshair and tooltip for the nearest logged day.
  const cross = svgEl("line", { y1: m.top, y2: m.top + ih, class: "chart__cross", visibility: "hidden" });
  const dot = svgEl("circle", { r: 5, fill: SERIES[0].color, class: "chart__ring", visibility: "hidden" });
  svg.append(cross, dot);
  const hit = svgEl("rect", { x: m.left, y: 0, width: iw, height: m.top + ih, fill: "transparent" });
  svg.append(hit);
  box.append(svg);
  const tip = tooltip(box);
  const points = data.series.map((d) => ({ d, px: x(d.date) }));
  function move(event) {
    const rect = svg.getBoundingClientRect();
    const px = event.clientX - rect.left;
    let best = null;
    for (const p of points) if (!best || Math.abs(p.px - px) < Math.abs(best.px - px)) best = p;
    if (!best) return;
    cross.setAttribute("x1", best.px);
    cross.setAttribute("x2", best.px);
    cross.setAttribute("visibility", "visible");
    if (best.d.average !== null) {
      dot.setAttribute("cx", best.px);
      dot.setAttribute("cy", y(best.d.average));
      dot.setAttribute("visibility", visible.average ? "visible" : "hidden");
    }
    const rows = [el("div", "chart__tip-title", dayLabel(best.d.date, { weekday: "short", day: "numeric", month: "short" }))];
    for (const s of SERIES) {
      const v = best.d[s.key];
      if (v !== null && v !== undefined) rows.push(tipLine(s.color, s.label, s.key === "average" ? `${fmt1(v)} ${averageBand(v).word}` : `${v} ${MOOD_WORDS[v]}`));
    }
    tip.show(best.px, y(best.d.average ?? 3), rows);
  }
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", () => {
    tip.hide();
    cross.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
  });
}

// One sentence above the chart: did mood go up, down or stay about the same? Compares the first and second half
// of the logged days.
function renderTrendSummary() {
  let line = $("trend-summary");
  if (!line) {
    line = el("p", "ins-verdict ins-trend-summary");
    line.id = "trend-summary";
    $("trend-legend").before(line);
  }
  const days = data.series.filter((d) => d.average !== null && d.average !== undefined);
  if (days.length < 6) {
    line.textContent = "Check in on a few more days to see which way your mood is heading.";
    return;
  }
  const half = Math.floor(days.length / 2);
  const mean = (list) => list.reduce((a, d) => a + d.average, 0) / list.length;
  const first = mean(days.slice(0, half));
  const second = mean(days.slice(days.length - half));
  const diff = second - first;
  const scores = [averageWithFace(first), " in the first half, ", averageWithFace(second), " in the second, out of 5"];
  if (Math.abs(diff) < 0.2) line.replaceChildren(`Your mood has stayed about the same ${rangeText(data.range)} (`, ...scores, ").");
  else line.replaceChildren(`Your mood has been ${diff > 0 ? "going up" : "going down"} ${rangeText(data.range)}: `, ...scores, ".");
}

function renderTrendTable() {
  const table = el("table");
  const head = el("tr");
  for (const h of ["Date", "Average", "Morning", "Afternoon", "Night"]) head.append(el("th", "", h));
  table.append(el("thead"));
  table.tHead.append(head);
  const body = el("tbody");
  for (const d of [...data.series].reverse()) {
    const row = el("tr");
    row.append(el("td", "", dayLabel(d.date, { weekday: "short", day: "numeric", month: "short" })),
      td(avgOrDash(d.average)), el("td", "", d.morning ?? "–"), el("td", "", d.afternoon ?? "–"),
      el("td", "", d.night ?? "–"));
    body.append(row);
  }
  table.append(body);
  $("trend-table").replaceChildren(table);
}

// --- Dot plots (time of day, weekday, kind of weather) ------------------------------------------
// Mood has no zero, so each row shows a dot on a 1-5 track instead of a bar from zero.

function dotPlot(container, rows) {
  const list = el("div", "dots");
  const scale = el("div", "dots__scale");
  scale.append(el("span"), (() => {
    const faces = el("span", "dots__faces");
    for (let v = 1; v <= 5; v++) faces.append(face(v, 36));
    return faces;
  })(), el("span"));
  list.append(scale);
  for (const r of rows) {
    const row = el("div", `dots__row${r.average === null ? " dots__row--empty" : ""}`);
    const label = el("div", "dots__label");
    label.append(el("span", "", r.label), el("small", "", r.count));
    const track = el("div", "dots__track");
    for (let v = 1; v <= 5; v++) {  // faint line under each face, so the dot reads against a mood
      const tick = el("span", "dots__tick");
      tick.style.left = `${((v - 1) / 4) * 100}%`;
      track.append(tick);
    }
    if (r.average !== null) {
      const dot = el("span", "dots__dot");
      dot.style.left = `${((r.average - 1) / 4) * 100}%`;
      dot.title = `${r.label}: ${fmt1(r.average)}`;
      track.append(dot);
    }
    const value = el("strong", "dots__value");
    value.append(avgOrDash(r.average));
    row.append(label, track, value);
    list.append(row);
  }
  container.replaceChildren(list);
}

function renderSlotsAndWeekdays() {
  dotPlot($("slot-chart"), data.slots.map((s) => ({
    label: s.slot.replace(/^./, (c) => c.toUpperCase()), average: s.average, count: plural(s.count, "check-in"),
  })));
  dotPlot($("weekday-chart"), data.weekdays.map((w) => ({
    label: w.weekday.slice(0, 3), average: w.average, count: plural(w.count, "check-in"),
  })));
}

// --- Weather ------------------------------------------------------------------------------------

function renderWeather() {
  const w = data.weather;
  const body = $("weather-body");
  body.replaceChildren();
  if (!w.has_location) {
    const p = el("div", "ins-callout");
    p.append(el("p", "", "To see how the weather lines up with your mood, set your town or city in Settings. It's optional, and we only keep it rounded to about 1 km."));
    const a = el("a", "btn btn--small", "Set my area");
    a.href = "/settings";
    p.append(a);
    body.append(p);
    return;
  }
  const where = el("p", "ins-sub", `Weather near ${w.place_name || "your area"}, from Open-Meteo. `);
  body.append(where);
  if (!w.fetch_ok) {
    body.append(el("p", "alert alert--info", "Some weather couldn't be loaded just now. It will fill in next time."));
  }
  if (w.days === 0) {
    body.append(el("p", "ins-muted", "No weather to compare yet. It appears here once you've checked in."));
    return;
  }

  const verdict = el("div", "ins-verdict");
  if (!w.enough) {
    verdict.append(el("p", "", `Not enough days to see a pattern yet: ${w.days} of the ${w.min_days} days needed. Keep checking in.`));
  } else {
    for (const s of [w.conditions_sentence, w.temperature.sentence]) if (s) verdict.append(el("p", "", s));
    if (!verdict.childElementCount) verdict.append(el("p", "", "No clear pattern with the weather so far."));
  }
  verdict.append(el("p", "ins-basis", `Based on ${plural(w.days, "day")} with both a check-in and weather.`));
  body.append(verdict);

  const grid = el("div", "ins-grid ins-grid--tight");
  const scatterBox = el("div");
  scatterBox.append(el("h3", "", "Warmest temperature and mood"));
  const chart = el("div", "chart");
  scatterBox.append(chart);
  const condBox = el("div");
  condBox.append(el("h3", "", "Sunny, cloudy or rainy"));
  const cond = el("div");
  condBox.append(cond);
  grid.append(scatterBox, condBox);
  body.append(grid);

  const details = el("details", "ins-table");
  details.append(el("summary", "", "Show weather as a table"));
  const scroll = el("div", "ins-table__scroll");
  const table = el("table");
  const head = el("tr");
  for (const h of ["Date", "Mood", "High °F", "High °C", "Rain mm", "Sun h", "Kind"]) head.append(el("th", "", h));
  table.append(el("thead"));
  table.tHead.append(head);
  const tb = el("tbody");
  for (const p of [...w.points].reverse()) {
    const row = el("tr");
    row.append(el("td", "", dayLabel(p.date)), td(avgOrDash(p.mood)), el("td", "", p.temp_high_c === null ? "–" : fmt1(toF(p.temp_high_c))), el("td", "", fmt1(p.temp_high_c)),
      el("td", "", fmt1(p.precipitation_mm)), el("td", "", fmt1(p.sunshine_hours)), el("td", "", p.condition || "–"));
    tb.append(row);
  }
  table.append(tb);
  scroll.append(table);
  details.append(scroll);
  body.append(details);

  dotPlot(cond, w.conditions.map((c) => ({
    label: CONDITION_LABELS[c.condition], average: c.average, count: plural(c.days, "day"),
  })));
  drawScatter(chart, w);
}

function drawScatter(box, w) {
  // Plotted in °F; the tooltip gives both.
  const pts = w.points.filter((p) => p.temp_high_c !== null && p.mood !== null)
    .map((p) => ({ ...p, temp_f: toF(p.temp_high_c) }));
  const width = box.clientWidth || 400;
  const height = 230;
  const m = { top: 12, right: 14, bottom: 34, left: 34 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;
  const temps = pts.map((p) => p.temp_f);
  let lo = Math.floor(Math.min(...temps) - 1);
  let hi = Math.ceil(Math.max(...temps) + 1);
  if (!pts.length) { lo = 32; hi = 68; }
  const x = (t) => m.left + ((t - lo) / Math.max(hi - lo, 1)) * iw;
  const y = (v) => m.top + ((5 - v) / 4) * ih;
  const svg = svgEl("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": `Scatter of each day's warmest temperature against its average mood, ${pts.length} days.` });
  for (let v = 1; v <= 5; v++) {
    svg.append(svgEl("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: "chart__grid" }));
    svg.append(svgEl("image", { href: `/img/${FACES[v]}.png`, x: 4, y: y(v) - 10, width: 20, height: 20 }));
  }
  const step = Math.max(1, Math.ceil((hi - lo) / (width < 400 ? 4 : 6)));
  for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) {
    const text = svgEl("text", { x: x(t), y: height - 18, class: "chart__tick", "text-anchor": "middle" });
    text.textContent = `${t}°`;
    svg.append(text);
  }
  const axis = svgEl("text", { x: m.left + iw / 2, y: height - 2, class: "chart__tick", "text-anchor": "middle" });
  axis.textContent = "Warmest temperature of the day (°F)";
  svg.append(axis);

  // Trend line (least squares), only when there's enough to talk about a trend.
  if (w.enough && pts.length >= 2 && w.temperature.r !== null) {
    const n = pts.length;
    const mx = temps.reduce((a, b) => a + b, 0) / n;
    const my = pts.reduce((a, p) => a + p.mood, 0) / n;
    const sxx = pts.reduce((a, p) => a + (p.temp_f - mx) ** 2, 0);
    const slope = pts.reduce((a, p) => a + (p.temp_f - mx) * (p.mood - my), 0) / sxx;
    const clamp = (v) => Math.min(5, Math.max(1, v));
    svg.append(svgEl("line", { x1: x(lo), x2: x(hi), y1: y(clamp(my + slope * (lo - mx))),
      y2: y(clamp(my + slope * (hi - mx))), class: "chart__ref" }));
  }
  const dots = pts.map((p) => {
    const c = svgEl("circle", { cx: x(p.temp_f), cy: y(p.mood), r: 5, fill: HONEY, class: "chart__ring" });
    svg.append(c);
    return { p, cx: x(p.temp_f), cy: y(p.mood) };
  });
  const hit = svgEl("rect", { x: m.left, y: m.top - 6, width: iw, height: ih + 12, fill: "transparent" });
  svg.append(hit);
  box.replaceChildren(svg);
  const tip = tooltip(box);
  function move(event) {
    const rect = svg.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const py = event.clientY - rect.top;
    let best = null;
    let bestD = Infinity;
    for (const d of dots) {
      const dist = (d.cx - px) ** 2 + (d.cy - py) ** 2;
      if (dist < bestD) { bestD = dist; best = d; }
    }
    if (!best || bestD > 30 ** 2) { tip.hide(); return; }
    tip.show(best.cx, best.cy, [
      el("div", "chart__tip-title", dayLabel(best.p.date, { weekday: "short", day: "numeric", month: "short" })),
      tipLine(null, "Mood", `${fmt1(best.p.mood)} ${averageBand(best.p.mood).word}`),
      tipLine(null, "Warmest", bothTemps(best.p.temp_high_c, 1)),
      tipLine(null, "Kind of day", best.p.condition || "–"),
    ]);
  }
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", () => tip.hide());
}

// --- Tags (diverging bars) ----------------------------------------------------------------------

// How big a change in average mood is, in words. Moods are 1 (mad) to 5 (great), so 1.0 is a whole step,
// like neutral to happy.
function changeWords(d) {
  const a = Math.abs(d);
  if (a < 0.15) return "no real difference";
  const dir = d > 0 ? "better" : "worse";
  if (a < 0.4) return `a little ${dir}`;
  if (a < 0.8) return dir;
  return `much ${dir}`;
}

function renderTags() {
  const body = $("tags-body");
  body.replaceChildren();
  if (!data.tags.length) {
    body.append(el("p", "ins-muted", "No tags yet. Add tags like \u201cwalked the dog\u201d or \u201ccoffee\u201d when you check in, and this shows which ones go with better days."));
    return;
  }
  const all = data.tags.flatMap((g) => g.tags).filter((t) => t.enough && t.effect !== null);
  const onDays = (name) => (/^(walked|saw|slept|ate|had|went|did|cooked|played|worked|read|ran)\b/i.test(name)
    ? `On days you ${name}` : `On days with \u201c${name}\u201d`);
  const up = all.length ? all.reduce((a, b) => (b.effect > a.effect ? b : a)) : null;
  const down = all.length ? all.reduce((a, b) => (b.effect < a.effect ? b : a)) : null;
  const sentence = (t) => `${onDays(t.name)}, your mood was ${changeWords(t.effect)} than on other days.`;
  const verdict = el("div", "ins-verdict");
  if (up && up.effect >= 0.2) verdict.append(el("p", "", sentence(up)));
  if (down && down.effect <= -0.2) verdict.append(el("p", "", sentence(down)));
  if (verdict.childElementCount) body.append(verdict);

  const legend = el("div", "tags__legend");
  const withKey = el("span", "tags__legend-item");
  withKey.append(el("span", "tags__dot tags__dot--with tags__dot--key"), el("span", "", "days with the tag"));
  const withoutKey = el("span", "tags__legend-item");
  withoutKey.append(el("span", "tags__dot tags__dot--without tags__dot--key"), el("span", "", "days without it"));
  legend.append(withKey, withoutKey);
  body.append(legend);

  const pos = (v) => `${((v - 1) / 4) * 100}%`;
  const scale = el("div", "tags__row tags__scale");
  scale.setAttribute("aria-hidden", "true");
  const faces = el("span", "dots__faces");
  for (let v = 1; v <= 5; v++) faces.append(face(v, 36));
  scale.append(el("span"), faces, el("span"));

  for (const [index, group] of data.tags.entries()) {
    const section = el("div", "tags__group");
    section.append(el("h3", "", group.label));
    if (index === 0) section.append(scale);
    for (const t of group.tags) {
      const row = el("div", `tags__row${t.enough ? "" : " tags__row--few"}`);
      const label = el("div", "tags__label");
      label.append(el("span", "tags__name", t.name), el("small", "", `${plural(t.days_with, "day")} with · ${t.days_without} without`));
      const track = el("div", "dots__track");
      for (let v = 1; v <= 5; v++) {
        const tick = el("span", "dots__tick");
        tick.style.left = pos(v);
        track.append(tick);
      }
      let value;
      if (t.enough && t.effect !== null) {
        const lo = Math.min(t.mood_with, t.mood_without);
        const link = el("span", `tags__link ${t.effect >= 0 ? "tags__link--up" : "tags__link--down"}`);
        link.style.left = pos(lo);
        link.style.width = `${(Math.abs(t.mood_with - t.mood_without) / 4) * 100}%`;
        const without = el("span", "tags__dot tags__dot--without");
        without.style.left = pos(t.mood_without);
        without.title = `Without: ${fmt1(t.mood_without)} out of 5`;
        const withDot = el("span", "tags__dot tags__dot--with");
        withDot.style.left = pos(t.mood_with);
        withDot.title = `With ${t.name}: ${fmt1(t.mood_with)} out of 5`;
        track.append(link, without, withDot);
        const words = changeWords(t.effect);
        const same = words === "no real difference";
        value = el("strong", `tags__value${same ? "" : t.effect > 0 ? " tags__value--up" : " tags__value--down"}`, words);
        row.setAttribute("aria-label", `${t.name}: mood ${fmt1(t.mood_with)} out of 5 with it, ${fmt1(t.mood_without)} without. ${words}.`);
      } else {
        value = el("span", "tags__value tags__value--few", "too few days");
      }
      row.append(label, track, value);
      section.append(row);
    }
    body.append(section);
  }
  body.append(el("p", "ins-basis", `Each dot is your average mood on those days, on the scale from mad to great. A tag needs at least 3 days with it and 3 without, and ${data.min_days} days in all, before it's compared. These are patterns, not proof that one thing causes another.`));
}

// --- Words --------------------------------------------------------------------------------------

function renderWords() {
  const k = data.keywords;
  const body = $("words-body");
  body.replaceChildren();
  if (!k.good.length && !k.bad.length) {
    body.append(el("p", "ins-muted", data.totals.notes
      ? "No words stand out yet. As you write more notes, the ones that go with good and harder check-ins will show up here."
      : "Add a short note when you check in, and the words that go with good and harder check-ins will show up here."));
    return;
  }
  const grid = el("div", "ins-grid ins-grid--tight");
  for (const [list, title, cls, n] of [[k.good, "On good check-ins", "chip--good", k.good_notes],
    [k.bad, "On harder check-ins", "chip--bad", k.bad_notes]]) {
    const col = el("div");
    col.append(el("h3", "", title));
    if (!list.length) {
      col.append(el("p", "ins-muted", "Nothing stands out yet."));
    } else {
      const chips = el("ul", "chips");
      for (const w of list) {
        const chip = el("li", `chip ${cls}`);
        chip.append(el("span", "", w.word), el("small", "", `${w.count}×`));
        chips.append(chip);
      }
      col.append(chips);
    }
    col.append(el("p", "ins-basis", `From ${plural(n, "note")}.`));
    grid.append(col);
  }
  body.append(grid);
}

// --- AI summary ---------------------------------------------------------------------------------

const AI_REASONS = {
  not_configured: "AI summaries aren't set up on this site yet, so the button is turned off.",
  not_opted_in: "AI summaries are off. They need your notes to be sent to an AI service, so they only work if you turn them on in Settings.",
  used_today: "You've had today's summary. You can ask for a new one tomorrow.",
  site_cap: "moodbee has reached today's limit for AI summaries. Please try again tomorrow.",
};

function renderAi(s) {
  const card = $("ai-card");
  const body = $("ai-body");
  card.hidden = false;
  body.replaceChildren();
  body.append(el("p", "ins-sub", "A short, kind summary of what seems to lift and lower your mood, written by AI. It is a reflection on your diary, not medical advice."));
  const note = el("p", "ins-ai__privacy");
  note.append(el("strong", "", "What is sent: "),
    `when you press the button, the moods, tags, notes and weather from your last ${s.period_days} days are sent to the AI service that writes it. Your email and name are not sent.`);
  body.append(note);

  const actions = el("div", "ins-ai__actions");
  const button = el("button", "btn btn--honey", `Summarize my last ${s.period_days} days`);
  button.type = "button";
  button.disabled = !s.available;
  actions.append(button);
  if (!s.available && s.reason) {
    const why = el("p", "ins-ai__why", AI_REASONS[s.reason] || "");
    if (s.reason === "not_opted_in") {
      const a = el("a", "", "Open Settings");
      a.href = "/settings#ai-heading";
      why.append(" ", a);
    }
    actions.append(why);
  }
  body.append(actions);

  const out = el("div", "ins-ai__out");
  if (s.latest) showSummary(out, s.latest);
  body.append(out);

  button.addEventListener("click", async () => {
    button.disabled = true;
    button.setAttribute("aria-busy", "true");
    button.textContent = "Writing your summary…";
    status.textContent = "Writing your summary. This can take a little while.";
    try {
      const res = await api.post("/insights/summary");
      renderAi(res.status);
      status.textContent = "Your summary is ready.";
    } catch (err) {
      errorBox.textContent = err.message;
      button.textContent = `Summarize my last ${s.period_days} days`;
      button.removeAttribute("aria-busy");
      button.disabled = false;
    }
  });
}

function showSummary(out, summary) {
  const box = el("article", "ins-ai__summary");
  const when = new Date(summary.created_at).toLocaleDateString(undefined, { day: "numeric", month: "long" });
  box.append(el("p", "ins-basis", `Written ${when}, for ${dayLabel(summary.period_start)} to ${dayLabel(summary.period_end)}.`));
  // Plain text only (never HTML): lines starting with "- " become a list.
  let list = null;
  for (const line of summary.text.split("\n")) {
    const text = line.trim();
    if (!text) { list = null; continue; }
    if (text.startsWith("- ") || text.startsWith("• ")) {
      if (!list) { list = el("ul"); box.append(list); }
      list.append(el("li", "", text.slice(2)));
    } else {
      list = null;
      box.append(el("p", "", text));
    }
  }
  out.replaceChildren(box);
}

// --- Loading ------------------------------------------------------------------------------------

function renderAll() {
  renderTiles();
  renderLegend();
  renderTrend();
  renderTrendTable();
  renderSlotsAndWeekdays();
  renderWeather();
  renderTags();
  renderWords();
}

// `range` is a number of days (30, 60, 90) or { start, end } for a custom range.
async function load(range) {
  errorBox.textContent = "";
  $("ins-loading").hidden = false;
  const query = typeof range === "number" ? `days=${range}`
    : `start=${encodeURIComponent(range.start)}&end=${encodeURIComponent(range.end)}`;
  try {
    data = await api.get(`/insights?${query}`);
  } catch (err) {
    errorBox.textContent = err.message;
    $("ins-loading").hidden = true;
    return;
  }
  $("ins-loading").hidden = true;
  const empty = data.totals.entries === 0;
  $("ins-empty").hidden = !empty;
  $("ins-content").hidden = empty;
  if (!empty) {
    // Four lines are hard to read: start with the daily average; the boxes add the times of day.
    if (!load.touched) visible = { average: true, morning: false, afternoon: false, night: false };
    renderAll();
  }
  status.textContent = empty ? "No check-ins yet." : `Showing check-ins ${rangeText(data.range)}.`;
}

// Custom range: two date fields, shown when "Custom" is picked. They start at the last 30 days.
const customForm = $("ins-custom");
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function openCustom() {
  const startBox = $("custom-start");
  const endBox = $("custom-end");
  const today = data?.range?.today || isoDay(new Date());
  endBox.max = startBox.max = today;
  endBox.value = today;  // a custom range ends today unless the user picks another day
  showTodayAlias();
  if (!startBox.value) {
    const d = parseDay(endBox.value);
    d.setDate(d.getDate() - 29);
    startBox.value = isoDay(d);
  }
  customForm.hidden = false;
  startBox.focus();
}
// "today" next to the To box while it is set to today
function showTodayAlias() {
  const endBox = $("custom-end");
  $("custom-end-today").hidden = endBox.value !== endBox.max;
}
$("custom-end").addEventListener("input", showTodayAlias);
customForm.addEventListener("submit", (event) => {
  event.preventDefault();
  load({ start: $("custom-start").value, end: $("custom-end").value });
});

for (const radio of document.querySelectorAll('input[name="range"]')) {
  radio.addEventListener("change", () => {
    if (radio.value === "custom") return openCustom();
    customForm.hidden = true;
    load(Number(radio.value));
  });
}
$("trend-legend").addEventListener("change", () => { load.touched = true; });

let resizeTimer;
let lastWidth = window.innerWidth;
window.addEventListener("resize", () => {
  if (window.innerWidth === lastWidth) return;
  lastWidth = window.innerWidth;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (data && data.totals.entries) { renderTrend(); renderWeather(); } }, 150);
});

await load(30);
api.get("/insights/summary").then(renderAi).catch(() => {});
