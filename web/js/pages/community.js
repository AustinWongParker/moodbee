// Community page: how other bees are doing in the viewer's region, country and the world, from
// GET /api/community. Charts drawn by hand in SVG/HTML (no chart library, no CDN), like Insights.
import { api } from "../api.js";
import { session } from "../layout.js";
import "../title-bee.js";

await session;

const SVG = "http://www.w3.org/2000/svg";
const FACES = { 1: "mad1", 2: "upset2", 3: "neutral3", 4: "happy4", 5: "great5" };
const MOOD_WORDS = { 1: "mad", 2: "upset", 3: "neutral", 4: "happy", 5: "great" };
// Mood mix, mad to great: blue for the hard end, honey for the good end, grey in the middle.
const MIX_COLORS = { 1: "#1f5fae", 2: "#7fb0ea", 3: "#d8d2c4", 4: "#f8d55a", 5: "#c48a00" };
const LINE = "#1d1c1a";
const EVENT = "#c0471b";
const AREAS = ["local", "country", "global"];
const NOT_ENOUGH = "Not enough bees yet";

const $ = (id) => document.getElementById(id);
const errorBox = $("com-error");
const status = $("status");
let data = null;
let current = null;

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
function pct(v) {
  if (v === null || v === undefined) return "–";
  const text = Math.abs(v).toFixed(Math.abs(v) < 10 ? 1 : 0);
  return Number(text) === 0 ? "±0%" : `${v > 0 ? "+" : "−"}${text}%`;
}
const share = (v) => `${Math.round(v * 100)}%`;
const parseDay = (s) => new Date(`${s}T12:00:00`);
const dayLabel = (s, opts = { day: "numeric", month: "short" }) => parseDay(s).toLocaleDateString(undefined, opts);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const moodOf = (v) => Math.min(5, Math.max(1, Math.round(v)));

function face(mood, size = 20) {
  const img = el("img", "com-face");
  img.src = `/img/${FACES[mood]}.png`;
  img.alt = "";
  img.width = size;
  img.height = size;
  return img;
}

function trendClass(v) {
  return v === null || v === undefined ? "" : v > 0 ? " com-up" : v < 0 ? " com-down" : "";
}

function tooltip(box) {
  const tip = el("div", "chart__tip");
  tip.hidden = true;
  box.append(tip);
  return {
    show(x, y, nodes) {
      tip.replaceChildren(...nodes);
      tip.hidden = false;
      const w = tip.offsetWidth;
      tip.style.left = `${Math.min(Math.max(x - w / 2, 0), box.clientWidth - w)}px`;
      tip.style.top = `${Math.max(y - tip.offsetHeight - 12, 0)}px`;
    },
    hide() { tip.hidden = true; },
  };
}

function tipLine(label, value) {
  const row = el("div", "chart__tip-row");
  row.append(el("span", "", label), el("strong", "", value));
  return row;
}

// --- Tabs ---------------------------------------------------------------------------------------

function renderTabs() {
  for (const key of AREAS) {
    const tab = $(`tab-${key}`);
    const area = data.areas[key];
    tab.textContent = key === "global" ? "Global" : area.available ? area.name : key === "local" ? "Local" : "Country";
    tab.title = key === "local" ? "Local: your state or region" : key === "country" ? "Your country" : "The whole world";
    tab.setAttribute("aria-selected", String(key === current));
    tab.tabIndex = key === current ? 0 : -1;
  }
}

function select(key, focus = false) {
  current = key;
  renderTabs();
  if (focus) $(`tab-${key}`).focus();
  renderArea();
}

for (const key of AREAS) {
  $(`tab-${key}`).addEventListener("click", () => select(key));
}
$("com-tabs").addEventListener("keydown", (event) => {
  const i = AREAS.indexOf(current);
  let next = null;
  if (event.key === "ArrowRight") next = AREAS[(i + 1) % AREAS.length];
  else if (event.key === "ArrowLeft") next = AREAS[(i + AREAS.length - 1) % AREAS.length];
  else if (event.key === "Home") next = AREAS[0];
  else if (event.key === "End") next = AREAS[AREAS.length - 1];
  if (next) {
    event.preventDefault();
    select(next, true);
  }
});

// --- One area -----------------------------------------------------------------------------------

function renderNoArea(key, area) {
  const box = $("com-noarea");
  const what = key === "local" ? "your state or region" : "your country";
  const why = area.reason === "no_region"
    ? "Your area came from your device's location, which doesn't tell us your state or region."
    : "You haven't set your area yet.";
  const link = el("a", "", "Choose your town in Settings");
  link.href = "/settings";
  box.replaceChildren(el("strong", "", `To see ${what}: `), document.createTextNode(`${why} `), link,
    document.createTextNode(". Global is open to everyone."));
  box.hidden = false;
}

function renderArea() {
  const area = data.areas[current];
  $("com-panel").setAttribute("aria-labelledby", `tab-${current}`);
  $("com-noarea").hidden = true;
  if (!area.available) {
    renderNoArea(current, area);
    $("com-body").hidden = true;
    status.textContent = `${$(`tab-${current}`).textContent}: no area set.`;
    return;
  }
  $("com-body").hidden = false;
  $("com-bots").hidden = !area.includes_bots;
  renderTiles(area);
  renderTrend(area);
  renderTrendTable(area);
  renderMix(area);
  renderRanking(area);
  renderEvents(area);
  status.textContent = `Showing ${area.name}.`;
}

function renderTiles(area) {
  const t = area.today;
  const now = t.today;
  const span = area.range.days === 7 ? "the last week" : `the last ${area.range.days} days`;
  const tiles = [
    ["Busy bees", area.enough ? String(area.bees) : "–", area.enough ? `shared a check-in in ${span}` : NOT_ENOUGH],
    ["Today", now.enough ? fmt1(now.average) : "–",
      now.enough ? `about ${MOOD_WORDS[moodOf(now.average)]}, from ${plural(now.bees, "bee")}` : NOT_ENOUGH, now.enough ? moodOf(now.average) : null],
    ["vs yesterday", pct(t.vs_yesterday_pct), t.yesterday.enough ? `yesterday ${fmt1(t.yesterday.average)}` : NOT_ENOUGH, null, t.vs_yesterday_pct],
    ["vs last week", pct(t.vs_last_week_pct), t.last_week.enough ? `same day last week ${fmt1(t.last_week.average)}` : NOT_ENOUGH, null, t.vs_last_week_pct],
  ];
  $("com-tiles").replaceChildren(...tiles.map(([label, value, note, mood, change]) => {
    const tile = el("div", "card com-tile");
    const v = el("p", `com-tile__value${trendClass(change)}`, value);
    if (mood) v.prepend(face(mood, 26));
    tile.append(el("p", "com-tile__label", label), v, el("p", "com-tile__note", note));
    return tile;
  }));
}

function renderTrend(area) {
  const box = $("trend-chart");
  box.replaceChildren();
  const shown = area.series.filter((d) => d.enough).length;
  $("trend-sub").textContent = `Each day's average mood across ${area.name === "Global" ? "the world" : area.name}. `
    + (shown < area.series.length ? `Days with fewer than ${area.min_bees} bees are left out.` : "");
  if (shown === 0) {
    box.append(el("p", "com-empty", `${NOT_ENOUGH}: once ${area.min_bees} or more bees share a check-in on the same day, the trend shows here.`));
    return;
  }
  const width = box.clientWidth || 600;
  const height = width < 500 ? 220 : 260;
  const m = { top: 22, right: 14, bottom: 28, left: 34 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;
  const start = parseDay(area.range.start).getTime();
  const end = parseDay(area.range.end).getTime();
  const x = (s) => m.left + ((parseDay(s).getTime() - start) / Math.max(end - start, 1)) * iw;
  const y = (v) => m.top + ((5 - v) / 4) * ih;

  const svg = svgEl("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": `Line chart of average mood in ${area.name} from ${dayLabel(area.range.start)} to ${dayLabel(area.range.end)}. The table below has the values.` });
  for (let v = 1; v <= 5; v++) {
    svg.append(svgEl("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: "chart__grid" }));
    svg.append(svgEl("image", { href: `/img/${FACES[v]}.png`, x: 4, y: y(v) - 10, width: 20, height: 20 }));
  }
  const ticks = width < 500 ? 3 : Math.min(5, area.range.days - 1);
  for (let i = 0; i <= ticks; i++) {
    const t = new Date(start + ((end - start) * i) / ticks);
    const text = svgEl("text", { x: m.left + (iw * i) / ticks, y: height - 8, class: "chart__tick",
      "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" });
    text.textContent = t.toLocaleDateString(undefined, { day: "numeric", month: "short" });
    svg.append(text);
  }

  // Event markers: a dashed line and a numbered flag, matching the list below.
  area.events.forEach((ev, i) => {
    const ex = x(ev.date);
    svg.append(svgEl("line", { x1: ex, x2: ex, y1: m.top, y2: m.top + ih, class: "chart__event" }));
    svg.append(svgEl("circle", { cx: ex, cy: m.top - 10, r: 8, fill: EVENT }));
    const n = svgEl("text", { x: ex, y: m.top - 6, class: "chart__event-num", "text-anchor": "middle" });
    n.textContent = String(i + 1);
    svg.append(n);
  });

  // The line, broken where a day has too few bees.
  let path = "";
  let gap = true;
  const lonely = [];
  area.series.forEach((d, i) => {
    if (!d.enough) { gap = true; return; }
    path += `${gap ? "M" : "L"}${x(d.date).toFixed(1)},${y(d.average).toFixed(1)}`;
    const next = area.series[i + 1];
    if (gap && (!next || !next.enough)) lonely.push(d);
    gap = false;
  });
  svg.append(svgEl("path", { d: path, fill: "none", stroke: LINE, "stroke-width": 2.5,
    "stroke-linejoin": "round", "stroke-linecap": "round" }));
  for (const d of lonely) svg.append(svgEl("circle", { cx: x(d.date), cy: y(d.average), r: 3.5, fill: LINE, class: "chart__ring" }));

  const cross = svgEl("line", { y1: m.top, y2: m.top + ih, class: "chart__cross", visibility: "hidden" });
  const dot = svgEl("circle", { r: 5, fill: LINE, class: "chart__ring", visibility: "hidden" });
  svg.append(cross, dot);
  const hit = svgEl("rect", { x: m.left, y: 0, width: iw, height: m.top + ih, fill: "transparent" });
  svg.append(hit);
  box.append(svg);
  const tip = tooltip(box);
  const events = new Map();
  for (const ev of area.events) events.set(ev.date, [...(events.get(ev.date) || []), ev.title]);
  const points = area.series.map((d) => ({ d, px: x(d.date) }));
  function move(event) {
    const px = event.clientX - svg.getBoundingClientRect().left;
    let best = null;
    for (const p of points) if (!best || Math.abs(p.px - px) < Math.abs(best.px - px)) best = p;
    if (!best) return;
    cross.setAttribute("x1", best.px);
    cross.setAttribute("x2", best.px);
    cross.setAttribute("visibility", "visible");
    const rows = [el("div", "chart__tip-title", dayLabel(best.d.date, { weekday: "short", day: "numeric", month: "short" }))];
    if (best.d.enough) {
      dot.setAttribute("cx", best.px);
      dot.setAttribute("cy", y(best.d.average));
      dot.setAttribute("visibility", "visible");
      rows.push(tipLine("Average", `${fmt1(best.d.average)} ${MOOD_WORDS[moodOf(best.d.average)]}`),
        tipLine("Bees", String(best.d.bees)));
    } else {
      dot.setAttribute("visibility", "hidden");
      rows.push(el("div", "", NOT_ENOUGH));
    }
    for (const title of events.get(best.d.date) || []) rows.push(el("div", "chart__tip-event", title));
    tip.show(best.px, best.d.enough ? y(best.d.average) : m.top + ih / 2, rows);
  }
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", () => {
    tip.hide();
    cross.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
  });
}

function renderTrendTable(area) {
  const table = el("table");
  const head = el("tr");
  for (const h of ["Date", "Average", "Bees"]) head.append(el("th", "", h));
  table.append(el("thead"));
  table.tHead.append(head);
  const body = el("tbody");
  for (const d of [...area.series].reverse()) {
    const row = el("tr");
    row.append(el("td", "", dayLabel(d.date, { weekday: "short", day: "numeric", month: "short" })));
    if (d.enough) row.append(el("td", "", fmt1(d.average)), el("td", "", String(d.bees)));
    else row.append(Object.assign(el("td", "com-muted", `fewer than ${area.min_bees}`), { colSpan: 2 }));
    body.append(row);
  }
  table.append(body);
  $("trend-table").replaceChildren(table);
}

function renderMix(area) {
  const body = $("mix-body");
  const mix = area.mix;
  if (!mix.enough) {
    $("mix-sub").textContent = "";
    body.replaceChildren(el("p", "com-empty", NOT_ENOUGH));
    return;
  }
  $("mix-sub").textContent = `Share of each face in ${plural(mix.checkins, "shared check-in")} from ${plural(mix.bees, "bee")}.`;
  const bar = el("div", "mix__bar");
  bar.setAttribute("aria-hidden", "true");
  for (const s of mix.shares) {
    if (!s.share) continue;
    const part = el("span", "mix__part");
    part.style.flexGrow = String(s.share);
    part.style.background = MIX_COLORS[s.mood];
    bar.append(part);
  }
  const list = el("ul", "mix__list");
  for (const s of [...mix.shares].reverse()) {
    const item = el("li", "mix__item");
    const key = el("span", "mix__key");
    key.style.background = MIX_COLORS[s.mood];
    item.append(key, face(s.mood, 22), el("span", "mix__name", s.name), el("strong", "mix__share", share(s.share)));
    list.append(item);
  }
  body.replaceChildren(bar, list);
}

function renderRanking(area) {
  const card = $("rank-card");
  card.parentElement.classList.toggle("com-grid--one", area.ranking === null);
  if (area.ranking === null) { card.hidden = true; return; }
  card.hidden = false;
  const what = current === "global" ? "countries" : "states and regions";
  $("rank-heading").textContent = current === "global" ? "Happiest countries today" : "Happiest regions today";
  $("rank-sub").textContent = `Today's average mood, for ${what} with at least ${area.min_bees} bees checking in.`;
  if (!area.ranking.length) {
    $("rank-body").replaceChildren(el("p", "com-empty", `${NOT_ENOUGH} in any of the ${what} today.`));
    return;
  }
  const list = el("ol", "rank");
  area.ranking.forEach((g, i) => {
    const item = el("li", "rank__item");
    const name = el("span", "rank__name");
    name.append(el("span", "", g.name), el("small", "", plural(g.bees, "bee")));
    item.append(el("span", "rank__pos", String(i + 1)), face(moodOf(g.average), 24), name,
      el("strong", "rank__value", fmt1(g.average)));
    list.append(item);
  });
  $("rank-body").replaceChildren(list);
}

function renderEvents(area) {
  const body = $("events-body");
  if (!area.events.length) {
    body.replaceChildren(el("p", "com-empty", `No events in ${area.name === "Global" ? "the world" : area.name} in this time range.`));
    return;
  }
  const list = el("ol", "events");
  area.events.forEach((ev, i) => {
    const item = el("li", "event");
    const head = el("div", "event__head");
    head.append(el("span", "event__num", String(i + 1)));
    const title = el("div", "event__title");
    const where = ev.scope === "local" && current === "country" ? ` · ${ev.region}` : "";
    title.append(el("strong", "", ev.title), el("small", "", `${dayLabel(ev.date, { weekday: "short", day: "numeric", month: "short" })}${where}`));
    head.append(title);
    item.append(head);
    if (ev.description) item.append(el("p", "event__desc", ev.description));
    if (!ev.enough) {
      item.append(el("p", "com-empty", `${NOT_ENOUGH} around this day to compare.`));
    } else {
      const cmp = el("div", "event__cmp");
      for (const [label, s] of [["3 days before", ev.before], ["Day of and after", ev.after]]) {
        const side = el("div", "event__side");
        const v = el("p", "event__avg", fmt1(s.average));
        v.prepend(face(moodOf(s.average), 24));
        side.append(el("p", "event__label", label), v,
          el("p", "event__note", `${share(s.good_share)} happy or great · ${share(s.hard_share)} upset or mad`));
        cmp.append(side);
      }
      const change = el("div", `event__change${trendClass(ev.change_pct)}`);
      change.append(el("strong", "", pct(ev.change_pct)), el("small", "", "change in average"));
      cmp.append(change);
      item.append(cmp);
      // A steady average can hide a split: more bees feeling good and more feeling bad at once.
      const goodUp = ev.after.good_share - ev.before.good_share;
      const hardUp = ev.after.hard_share - ev.before.hard_share;
      if (goodUp >= 0.05 && hardUp >= 0.05) {
        item.append(el("p", "event__split", `Feelings split: happy or great went from ${share(ev.before.good_share)} to ${share(ev.after.good_share)}, and upset or mad from ${share(ev.before.hard_share)} to ${share(ev.after.hard_share)}.`));
      }
      item.append(el("p", "com-basis", `From ${plural(ev.before.bees, "bee")} before and ${plural(ev.after.bees, "bee")} after.`));
    }
    list.append(item);
  });
  body.replaceChildren(list);
}

// --- Loading ------------------------------------------------------------------------------------

async function load(days) {
  errorBox.textContent = "";
  $("com-loading").hidden = false;
  try {
    data = await api.get(`/community?days=${days}`);
  } catch (err) {
    errorBox.textContent = err.message;
    $("com-loading").hidden = true;
    return;
  }
  $("com-loading").hidden = true;
  $("com-panel").hidden = false;
  if (!current) current = data.areas.local.available ? "local" : data.areas.country.available ? "country" : "global";
  renderTabs();
  renderArea();
}

for (const radio of document.querySelectorAll('input[name="range"]')) {
  radio.addEventListener("change", () => load(Number(radio.value)));
}

let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (data && data.areas[current].available) renderTrend(data.areas[current]); }, 150);
});

load(30);
