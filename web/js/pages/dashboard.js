// Dashboard (home after sign-in): today's check-ins, how mood is moving, weather. Drawn by hand in SVG,
// in the same style as Insights (no chart library, no CDN). Data from GET /api/dashboard.
import { api } from "../api.js";
import { session } from "../layout.js";
import { isLateNight, slotAt } from "../slots.js";
import { offerDeviceZone } from "../tz-prompt.js";
import { flyAround } from "../bee-flight.js";
import { bothTemps, toF } from "../temps.js";

const user = await session;

const SVG = "http://www.w3.org/2000/svg";
const FACES = { 1: "mad1", 2: "upset2", 3: "neutral3", 4: "happy4", 5: "great5" };
const MOOD_WORDS = { 1: "mad", 2: "upset", 3: "neutral", 4: "happy", 5: "great" };
// Icons for check-ins not done yet: sunrise, sun, moon (fixed markup, no user data).
const SLOT_ICON = {
  morning: '<path d="M4 18h16M7 18a5 5 0 0 1 10 0M12 7v3M5.6 10.6l1.8 1.8M18.4 10.6l-1.8 1.8M3 14.5h2M19 14.5h2"/>',
  afternoon: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M3 12h2M19 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  night: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
};
const SLOTS = [
  { key: "morning", label: "Morning" },
  { key: "afternoon", label: "Afternoon" },
  { key: "night", label: "Night" },
];
const HONEY = "#c48a00";
const BLUE = "#257de0";

const $ = (id) => document.getElementById(id);
const errorBox = $("dash-error");
const status = $("status");
let data = null;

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
const parseDay = (s) => new Date(`${s}T12:00:00`);
const dayLabel = (s, opts = { weekday: "short", day: "numeric", month: "short" }) => parseDay(s).toLocaleDateString(undefined, opts);
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const moodWord = (v) => MOOD_WORDS[Math.min(5, Math.max(1, Math.round(v)))];

function face(mood, size = 20, className = "dash-face") {
  const img = el("img", className);
  img.src = `/img/${FACES[Math.min(5, Math.max(1, Math.round(mood)))]}.png`;
  img.alt = "";
  img.width = size;
  img.height = size;
  return img;
}

// Same hours as the Today page (js/slots.js), on the clock of the account's time zone, which the server's "today" uses.
let accountZone = null;
const currentSlot = () => slotAt(new Date(), accountZone);

// --- Weather icons (WMO codes) ------------------------------------------------------------------

function weatherKind(w) {
  if (!w) return null;
  const c = w.weather_code;
  if (c !== null && c !== undefined) {
    if (c >= 95) return "storm";
    if ((c >= 71 && c <= 77) || c === 85 || c === 86) return "snow";
    if (c >= 51) return "rain";
    if (c === 45 || c === 48) return "fog";
    if (c === 3) return "cloud";
    if (c === 2) return "partly";
    return "sun";
  }
  return { sunny: "sun", cloudy: "cloud", rainy: "rain" }[w.condition] || null;
}

const KIND_LABELS = { sun: "Sunny", partly: "Partly cloudy", cloud: "Cloudy", fog: "Foggy", rain: "Rainy",
  snow: "Snowy", storm: "Stormy" };

// Draws a small icon into a 24x24 box at (x, y) inside `parent` (an SVG element).
function drawWeatherIcon(parent, kind, x, y, size = 24) {
  const g = svgEl("g", { transform: `translate(${x},${y}) scale(${size / 24})`, "aria-hidden": "true" });
  const sun = (cx, cy, r) => {
    g.append(svgEl("circle", { cx, cy, r, fill: "#f4c430", stroke: HONEY, "stroke-width": 1.5 }));
  };
  const cloud = (dx = 0, dy = 0, fill = "#dfe6ee") => {
    g.append(svgEl("path", { d: `M${6 + dx} ${18 + dy}h11a4 4 0 0 0 0-8 5.5 5.5 0 0 0-10.6 1.2A3.5 3.5 0 0 0 ${6 + dx} ${18 + dy}z`,
      fill, stroke: "#7d8a99", "stroke-width": 1.4, "stroke-linejoin": "round" }));
  };
  if (kind === "sun") {
    sun(12, 12, 5);
    for (let i = 0; i < 8; i++) {
      const a = (i * Math.PI) / 4;
      g.append(svgEl("line", { x1: 12 + Math.cos(a) * 7.5, y1: 12 + Math.sin(a) * 7.5, x2: 12 + Math.cos(a) * 10,
        y2: 12 + Math.sin(a) * 10, stroke: HONEY, "stroke-width": 1.6, "stroke-linecap": "round" }));
    }
  } else if (kind === "partly") {
    sun(9, 9, 4.5);
    cloud(1, 1, "#f1f4f7");
  } else if (kind === "cloud" || kind === "fog") {
    cloud(0, -2);
    if (kind === "fog") {
      for (const yy of [20, 23]) g.append(svgEl("line", { x1: 5, x2: 19, y1: yy, y2: yy, stroke: "#7d8a99", "stroke-width": 1.4, "stroke-linecap": "round" }));
    }
  } else if (kind === "rain" || kind === "storm" || kind === "snow") {
    cloud(0, -4);
    if (kind === "storm") {
      g.append(svgEl("path", { d: "M12 15l-2.5 4.5h3L11 24", fill: "none", stroke: HONEY, "stroke-width": 1.8, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    } else {
      for (const xx of [8, 12, 16]) {
        if (kind === "snow") g.append(svgEl("circle", { cx: xx, cy: 19 + (xx % 8 ? 2 : 0), r: 1.3, fill: "#7d8a99" }));
        else g.append(svgEl("line", { x1: xx, y1: 17, x2: xx - 1.5, y2: 21.5, stroke: BLUE, "stroke-width": 1.6, "stroke-linecap": "round" }));
      }
    }
  }
  parent.append(g);
  return g;
}

function weatherIconSvg(kind, size) {
  const svg = svgEl("svg", { width: size, height: size, viewBox: "0 0 24 24", "aria-hidden": "true", class: "dash-wx-icon" });
  drawWeatherIcon(svg, kind, 0, 0, 24);
  return svg;
}

// A tooltip shared by the charts: positioned inside the chart box (same as Insights).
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

// --- Greeting and today -------------------------------------------------------------------------

function renderHello() {
  const greeting = { morning: "Good Morning!", afternoon: "Good Afternoon!", night: "Good Evening!" }[currentSlot()];
  // The words sit in their own span, so the bee's drawing (added once, beside it) survives a new greeting.
  const heading = $("hello-heading");
  let words = heading.querySelector(".dash-hello__words");
  if (!words) {
    words = document.createElement("span");
    words.className = "dash-hello__words";
    heading.replaceChildren(words);
  }
  words.textContent = greeting;
  flyAround(heading);
  $("hello-date").textContent = dayLabel(data.today.date, { weekday: "long", day: "numeric", month: "long" });

  // After midnight (before 4am) the check-in happening now is last night's, which isn't one of today's three:
  // no circle is "now", and the circles link to today's date explicitly.
  const lateNight = isLateNight(new Date(), accountZone);
  const now = lateNight ? null : currentSlot();
  const slots = data.today.slots;
  $("today-slots").replaceChildren(...SLOTS.map((s) => {
    const mood = slots[s.key];
    const li = el("li", `dash-slot${mood ? " dash-slot--done" : ""}${s.key === now ? " dash-slot--now" : ""}`);
    const link = el("a", "dash-slot__link");
    link.href = lateNight ? `/today?date=${data.today.date}#slot-${s.key}` : `/today#slot-${s.key}`;
    const dot = el("span", "dash-slot__dot");
    if (mood) {
      dot.append(face(mood, 40, "dash-slot__face"));
      // Done: a green tick (fixed markup) on top of the glowing circle.
      const tick = el("span", "dash-slot__tick");
      tick.setAttribute("aria-hidden", "true");
      tick.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
      dot.append(tick);
    } else {
      dot.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
        stroke-linejoin="round" aria-hidden="true">${SLOT_ICON[s.key]}</svg><span class="dash-slot__plus" aria-hidden="true">+</span>`;
    }
    link.append(dot, el("span", "dash-slot__label", s.label));
    link.append(el("span", "visually-hidden", mood ? `: done, ${MOOD_WORDS[mood]}` : ": not yet, check in"));
    li.append(link);
    return li;
  }));

  const done = data.today.done;
  const btn = $("checkin-btn");
  btn.href = done === 3 ? "/today" : `/today#slot-${slots[now] ? SLOTS.find((s) => !slots[s.key]).key : now}`;
  let text;
  if (done === 3) {
    text = "All three check-ins done today. Lovely work, little bee.";
    btn.textContent = "See today";
    btn.classList.remove("btn--honey");
  } else if (slots[now]) {
    text = `${done} of 3 check-ins done today. Your ${now} one is in.`;
    btn.textContent = "Open today";
  } else {
    text = done ? `${done} of 3 check-ins done today.` : "No check-ins yet today.";
    btn.textContent = `Check in for the ${now === "night" ? "night" : now}`;
  }
  if (lateNight) {
    // Today's page opens last night's Night card at this hour.
    btn.href = "/today";
    btn.textContent = "Check in for last night";
    btn.classList.add("btn--honey");
  }
  $("today-status").textContent = text;
}

// --- % changes ----------------------------------------------------------------------------------

function changeTile(title, ch, describe) {
  const tile = el("div", "card dash-change");
  tile.append(el("p", "dash-change__label", title));
  if (!ch || ch.pct === null || ch.pct === undefined) {
    tile.classList.add("dash-change--none");
    tile.append(el("p", "dash-change__value", "–"), el("p", "dash-change__note", describe(null)));
    return tile;
  }
  const dir = ch.pct > 0.05 ? "up" : ch.pct < -0.05 ? "down" : "flat";
  tile.classList.add(`dash-change--${dir}`);
  const value = el("p", "dash-change__value");
  const arrow = el("span", "dash-change__arrow", dir === "up" ? "▲" : dir === "down" ? "▼" : "▶");
  arrow.setAttribute("aria-hidden", "true");
  const word = dir === "up" ? "up" : dir === "down" ? "down" : "no change,";
  value.append(arrow, el("span", "visually-hidden", `${word} `), `${dir === "flat" ? "" : ch.pct > 0 ? "+" : "−"}${Math.abs(ch.pct).toFixed(0)}%`);
  tile.append(value, el("p", "dash-change__note", describe(ch)));
  return tile;
}

function renderChanges() {
  const { day, week } = data.change;
  const dayTile = changeTile(day && day.latest.date === data.today.date ? "Today vs your last day" : "Your latest day vs the one before", day, (ch) => {
    if (!ch) return "Check in on two different days to compare them.";
    return `${fmt1(ch.latest.average)} on ${dayLabel(ch.latest.date)}, ${ch.diff >= 0 ? "from" : "down from"} ${fmt1(ch.previous.average)} on ${dayLabel(ch.previous.date)}.`;
  });
  const weekTile = changeTile("Last 7 days vs the 7 before", week, (ch) => {
    if (!ch) {
      if (!week.this_week.days) return "No check-ins in the last 7 days yet.";
      return "Nothing in the 7 days before to compare with yet.";
    }
    return `Average ${fmt1(ch.this_week.average)} over ${plural(ch.this_week.days, "day")}, against ${fmt1(ch.last_week.average)} over ${plural(ch.last_week.days, "day")}.`;
  });
  $("dash-changes").replaceChildren(dayTile, weekTile);
}

// --- Trend chart with a weather strip under it -------------------------------------------------

function chartGeometry(box) {
  const width = box.clientWidth || 600;
  const m = { top: 12, right: 14, bottom: 26, left: 34 };
  const n = data.trend.length;
  const iw = width - m.left - m.right;
  const x = (i) => m.left + (n === 1 ? iw / 2 : (i / (n - 1)) * iw);
  return { width, m, iw, x, n };
}

function renderTrend() {
  const box = $("trend-chart");
  box.replaceChildren();
  const { width, m, iw, x, n } = chartGeometry(box);
  const height = width < 500 ? 210 : 250;
  const ih = height - m.top - m.bottom;
  const y = (v) => m.top + ((5 - v) / 4) * ih;
  const trend = data.trend;

  const svg = svgEl("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": `Mood from ${dayLabel(data.range.start)} to ${dayLabel(data.range.end)}: a line through each day's average.` });
  for (let v = 1; v <= 5; v++) {
    svg.append(svgEl("line", { x1: m.left, x2: width - m.right, y1: y(v), y2: y(v), class: "chart__grid" }));
    svg.append(svgEl("image", { href: `/img/${FACES[v]}.png`, x: 4, y: y(v) - 10, width: 20, height: 20 }));
  }
  const ticks = data.range.days === 7 ? 6 : width < 500 ? 3 : 5;
  for (let i = 0; i <= ticks; i++) {
    const idx = Math.round(((n - 1) * i) / ticks);
    const text = svgEl("text", { x: x(idx), y: height - 6, class: "chart__tick",
      "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" });
    text.textContent = dayLabel(trend[idx].date, data.range.days === 7 ? { weekday: "short" } : { day: "numeric", month: "short" });
    svg.append(text);
  }

  // One smooth line through each logged day's average, joining across days with no check-in.
  const pts = [];
  trend.forEach((d, i) => { if (d.average !== null) pts.push([x(i), y(d.average)]); });
  if (pts.length === 1) svg.append(svgEl("circle", { cx: pts[0][0], cy: pts[0][1], r: 3.5, fill: HONEY }));
  else if (pts.length) {
    svg.append(svgEl("path", { d: smoothPath(pts), fill: "none", stroke: HONEY, "stroke-width": 3,
      "stroke-linejoin": "round", "stroke-linecap": "round" }));
  }
  const marker = svgEl("circle", { r: 4.5, fill: HONEY, class: "chart__ring", visibility: "hidden" });
  svg.append(marker);

  const cross = svgEl("line", { y1: m.top, y2: m.top + ih, class: "chart__cross", visibility: "hidden" });
  svg.append(cross);
  const hit = svgEl("rect", { x: m.left - 6, y: 0, width: iw + 12, height: m.top + ih, fill: "transparent" });
  svg.append(hit);
  box.append(svg);
  const tip = tooltip(box);
  function move(event) {
    const rect = svg.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const i = Math.max(0, Math.min(n - 1, Math.round(n === 1 ? 0 : ((px - m.left) / iw) * (n - 1))));
    const d = trend[i];
    cross.setAttribute("x1", x(i));
    cross.setAttribute("x2", x(i));
    cross.setAttribute("visibility", "visible");
    const rows = [el("div", "chart__tip-title", dayLabel(d.date))];
    rows.push(tipLine(HONEY, "That day", d.average === null ? "no check-in" : `${fmt1(d.average)} ${moodWord(d.average)}`));
    if (d.weather) {
      const kind = weatherKind(d.weather);
      const temp = d.weather.temp_high_c === null ? "" : bothTemps(d.weather.temp_high_c);
      rows.push(tipLine(null, KIND_LABELS[kind] || "Weather", temp || "–"));
    }
    if (d.average !== null) {
      marker.setAttribute("cx", x(i));
      marker.setAttribute("cy", y(d.average));
      marker.setAttribute("visibility", "visible");
    } else marker.setAttribute("visibility", "hidden");
    tip.show(x(i), y(d.average ?? 3), rows);
  }
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", () => {
    tip.hide();
    cross.setAttribute("visibility", "hidden");
    marker.setAttribute("visibility", "hidden");
  });
}

// A smooth curve through every point (monotone cubic, Fritsch-Carlson): it bends into each point without
// overshooting, so the line never goes above "great" or below "mad" between days.
function smoothPath(pts) {
  const n = pts.length;
  const dx = [];
  const slope = [];
  for (let i = 0; i < n - 1; i++) {
    dx.push(pts[i + 1][0] - pts[i][0]);
    slope.push((pts[i + 1][1] - pts[i][1]) / dx[i]);
  }
  const t = [slope[0]];
  for (let i = 1; i < n - 1; i++) {
    if (slope[i - 1] * slope[i] <= 0) t.push(0);
    else {
      const w1 = 2 * dx[i] + dx[i - 1];
      const w2 = dx[i] + 2 * dx[i - 1];
      t.push((w1 + w2) / (w1 / slope[i - 1] + w2 / slope[i]));
    }
  }
  t.push(slope[n - 2]);
  let d = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    d += `C${(pts[i][0] + h).toFixed(1)},${(pts[i][1] + t[i] * h).toFixed(1)} `
      + `${(pts[i + 1][0] - h).toFixed(1)},${(pts[i + 1][1] - t[i + 1] * h).toFixed(1)} `
      + `${pts[i + 1][0].toFixed(1)},${pts[i + 1][1].toFixed(1)}`;
  }
  return d;
}

// Mood and the weather: average mood by kind of day and by how warm it was, over the chosen range. Groups are
// broad (sunny / cloudy / wet) so each has enough days; a group needs MIN_GROUP days before it gets a bar.
const MIN_GROUP = 2;
const MIN_COMPARE = 3;   // days on each side before a sentence compares two groups
const WEATHER_GROUPS = [
  { key: "sunny", label: "Sunny", icon: "sun", kinds: ["sun", "partly"] },
  { key: "cloudy", label: "Cloudy", icon: "cloud", kinds: ["cloud", "fog"] },
  { key: "wet", label: "Rain or snow", icon: "rain", kinds: ["rain", "storm", "snow"] },
];

function moodBar(icon, label, avg, days, note) {
  const row = el("li", "dash-mw__row");
  const name = el("span", "dash-mw__name");
  if (icon) name.append(weatherIconSvg(icon, 22));
  const words = el("span", "dash-mw__words", label);
  if (note) words.append(el("small", "", note));
  name.append(words);
  const track = el("span", "dash-mw__track");
  if (days >= MIN_GROUP) {
    const bar = el("span", "dash-mw__bar");
    const share = Math.max((avg - 1) / 4, 0.02);  // 1 (mad) at the left edge, 5 (great) at the right
    bar.style.width = `${share * 100}%`;
    // The mad-to-great gradient spans the whole track, so where a bar stops shows the colour of that mood.
    bar.style.backgroundSize = `${100 / share}% 100%`;
    track.append(bar);
    const value = el("span", "dash-mw__value");
    value.append(face(avg, 18), `${fmt1(avg)} ${moodWord(avg)}`);
    row.append(name, track, value, el("span", "dash-mw__days", plural(days, "day")));
  } else {
    row.append(name, track, el("span", "dash-mw__value dash-muted", "–"),
      el("span", "dash-mw__days", days ? "only 1 day" : "no days"));
  }
  return row;
}

function renderWeatherStrip() {
  const box = $("weather-strip");
  box.replaceChildren();
  const w = data.weather;
  if (!w.has_location) return;
  const days = data.trend.filter((d) => d.weather && d.average !== null);
  const range = data.range.days;
  box.append(el("h3", "dash-mw__title", "Your mood and the weather"));
  if (days.length < 5) {
    box.append(el("p", "dash-muted", `Not enough days with both a check-in and weather yet: ${days.length} of 5. `
      + "Keep checking in and this shows how your mood goes with the kind of day and the temperature."));
    return;
  }
  const avgOf = (list) => list.reduce((a, d) => a + d.average, 0) / list.length;

  // By kind of day
  const groups = WEATHER_GROUPS.map((g) => {
    const list = days.filter((d) => g.kinds.includes(weatherKind(d.weather)));
    return { ...g, days: list.length, avg: list.length ? avgOf(list) : null };
  });
  const byKind = el("div", "dash-mw__part");
  byKind.append(el("p", "dash-mw__label", "By kind of day"));
  const kindList = el("ul", "dash-mw__list");
  for (const g of groups) kindList.append(moodBar(g.icon, g.label, g.avg, g.days));
  byKind.append(kindList);

  // By temperature: the cooler, middle and warmer third of these days
  const warm = days.filter((d) => d.weather.temp_high_c !== null)
    .sort((a, b) => a.weather.temp_high_c - b.weather.temp_high_c);
  const byTemp = el("div", "dash-mw__part");
  byTemp.append(el("p", "dash-mw__label", "By warmest temperature of the day"));
  const tempList = el("ul", "dash-mw__list");
  const thirds = [];
  if (warm.length >= 3) {
    const cut = (i) => Math.round((warm.length * i) / 3);
    const names = ["Cooler days", "In between", "Warmer days"];
    for (let i = 0; i < 3; i++) {
      const list = warm.slice(cut(i), cut(i + 1));
      if (!list.length) continue;
      const lo = list[0].weather.temp_high_c;
      const hi = list[list.length - 1].weather.temp_high_c;
      const span = Math.round(toF(lo)) === Math.round(toF(hi)) ? `${Math.round(toF(lo))}°F`
        : `${Math.round(toF(lo))}–${Math.round(toF(hi))}°F`;
      thirds.push({ name: names[i], days: list.length, avg: avgOf(list) });
      tempList.append(moodBar(null, names[i], avgOf(list), list.length, span));
    }
  }
  byTemp.append(tempList);

  // One sentence: the clearest difference, only with enough days on both sides.
  const candidates = [];
  const enough = groups.filter((g) => g.days >= MIN_COMPARE).sort((x, y) => y.avg - x.avg);
  if (enough.length >= 2) {
    const best = enough[0];
    const worst = enough[enough.length - 1];
    candidates.push({ diff: best.avg - worst.avg, a: `${best.label.toLowerCase()} days`, b: `${worst.label.toLowerCase()} days` });
  }
  if (thirds.length === 3 && thirds[0].days >= MIN_COMPARE && thirds[2].days >= MIN_COMPARE) {
    candidates.push({ diff: thirds[2].avg - thirds[0].avg, a: "warmer days", b: "cooler days" });
  }
  candidates.sort((x, y) => Math.abs(y.diff) - Math.abs(x.diff));
  const top = candidates[0];
  let sentence;
  if (!top) sentence = "Not enough days of each kind to compare yet.";
  else if (Math.abs(top.diff) < 0.2) sentence = "So far your mood looks about the same whatever the weather.";
  else {
    const [better, worse] = top.diff > 0 ? [top.a, top.b] : [top.b, top.a];
    sentence = `Your mood has been ${fmt1(Math.abs(top.diff))} higher on ${better} than on ${worse}.`;
  }
  const grid = el("div", "dash-mw");
  grid.append(byKind, byTemp);
  box.append(el("p", "dash-mw__sentence", sentence), grid,
    el("p", "dash-strip__caption", `Your average mood on each kind of day in the last ${range} days, with weather `
      + `near ${w.place_name || "your area"} from Open-Meteo. A pattern, not proof that the weather is the cause.`));
}

// --- Weather today -------------------------------------------------------------------------------

function renderWeatherToday() {
  const w = data.weather;
  const body = $("weather-today");
  body.replaceChildren();
  if (!w.has_location) {
    const p = el("div", "dash-callout");
    p.append(el("p", "", "Set your town or city in Settings to see the local weather here, next to your mood. It's optional, and we only keep it rounded to about 1 km."));
    const a = el("a", "btn btn--small", "Set my area");
    a.href = "/settings";
    p.append(a);
    body.append(p);
    return;
  }
  const t = w.today;
  if (!t) {
    body.append(el("p", "dash-muted", w.fetch_ok ? "No weather for today yet." : "The weather couldn't be loaded just now. It will fill in next time."));
    return;
  }
  const kind = weatherKind(t);
  const row = el("div", "dash-wx");
  row.append(weatherIconSvg(kind, 56));
  const text = el("div", "dash-wx__text");
  text.append(el("p", "dash-wx__kind", KIND_LABELS[kind] || "Today"));
  const temps = el("p", "dash-wx__temps");
  if (t.temp_high_c !== null) temps.append(el("strong", "", bothTemps(t.temp_high_c)));
  if (t.temp_low_c !== null) temps.append(` · low ${bothTemps(t.temp_low_c)}`);
  text.append(temps);
  if (t.precipitation_mm) text.append(el("p", "dash-muted", `${fmt1(t.precipitation_mm)} mm of rain`));
  row.append(text);
  body.append(row, el("p", "dash-basis", `Near ${w.place_name || "your area"}, from Open-Meteo.`));
}

// --- History Fun Fact ---------------------------------------------------------------------------

async function loadHistory() {
  let h;
  try {
    h = await api.get("/history/today");
  } catch {
    return; // a nice extra: if it can't load, the card stays hidden
  }
  if (!h.facts.length) return;
  $("history-heading").textContent = `History Fun Fact - ${h.label}`;
  $("history-facts").replaceChildren(...h.facts.map((f) => {
    const li = el("li", "dash-fact");
    li.append(el("span", "dash-fact__year", f.year < 0 ? `${-f.year} BC` : String(f.year)), el("span", "dash-fact__text", f.text));
    return li;
  }));
  const src = $("history-source");
  const a = el("a", "", h.source.name);
  a.href = h.source.url;
  a.rel = "noopener";
  const lic = el("a", "", h.source.license.name);
  lic.href = h.source.license.url;
  lic.rel = "noopener license";
  src.replaceChildren("Source: ", a, ' "On this day", ', lic, ".");
  $("history-card").hidden = false;
}

// --- A few numbers ------------------------------------------------------------------------------

function renderStats() {
  const s = data.stats;
  const items = [];
  const stat = (label, value, note, mood) => {
    const li = el("li", "dash-stat");
    const v = el("p", "dash-stat__value");
    if (mood) v.append(face(mood, 26));
    v.append(value);
    li.append(el("p", "dash-stat__label", label), v);
    if (note) li.append(el("p", "dash-stat__note", note));
    items.push(li);
  };
  const st = s.streak;
  stat("Streak", plural(st.days, "day"),
    st.days === 0 ? "Check in today to start one." : st.includes_today ? "in a row, today included" : "in a row. Check in today to keep it going!");
  if (s.best_day) stat("Best day this month", dayLabel(s.best_day.date), `average ${fmt1(s.best_day.average)}`, s.best_day.average);
  if (s.worst_day) stat("Hardest day this month", dayLabel(s.worst_day.date), `average ${fmt1(s.worst_day.average)}`, s.worst_day.average);
  if (s.common_mood) {
    const c = s.common_mood;
    stat("Most common mood", c.name.replace(/^./, (ch) => ch.toUpperCase()),
      `${c.count} of your ${plural(c.check_ins, "check-in")} in the last ${s.stats_days} days`, c.mood);
  }
  if (s.top_good_tag) {
    const t = s.top_good_tag;
    stat("Top tag on good days", t.name, `on ${t.days} of your ${plural(t.good_days, "good day")} (happy or great)`);
  }
  $("dash-stats").replaceChildren(...items);
  $("stats-card").hidden = false;
}

// --- Loading ------------------------------------------------------------------------------------

function renderCharts() {
  renderTrend();
  renderWeatherStrip();
}

async function load(days) {
  errorBox.textContent = "";
  try {
    data = await api.get(`/dashboard?days=${days}`);
  } catch (err) {
    errorBox.textContent = err.message;
    $("today-status").textContent = "";
    return;
  }
  renderHello();
  renderWeatherToday();
  $("dash-empty").hidden = data.has_entries;
  $("dash-content").hidden = !data.has_entries;
  if (data.has_entries) {
    renderChanges();
    renderCharts();
    renderStats();
  }
  status.textContent = data.has_entries ? `Showing the last ${days} days.` : "No check-ins yet.";
}

for (const radio of document.querySelectorAll('input[name="range"]')) {
  radio.addEventListener("change", () => load(Number(radio.value)));
}

let resizeTimer;
let lastWidth = window.innerWidth;
window.addEventListener("resize", () => {
  if (window.innerWidth === lastWidth) return;
  lastWidth = window.innerWidth;
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (data && data.has_entries) renderCharts(); }, 150);
});

accountZone = user?.timezone || null;
offerDeviceZone(user, (zone) => {
  accountZone = zone;
  load(Number(document.querySelector('input[name="range"]:checked')?.value) || 30);
  loadHistory(); // a new zone can mean a different date
});
loadHistory();
await load(30);
