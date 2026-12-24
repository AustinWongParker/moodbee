// Calendar page: a month of moods. Each day shows its three check-ins; hover, tap or press Enter on a day
// to see faces, notes and tags, with a link to edit that day on the Today page.
// /calendar shows this month; /calendar?month=YYYY-MM shows another.
import { api } from "../api.js";
import { session } from "../layout.js";
import "../title-bee.js";

const SLOTS = [
  { key: "morning", label: "Morning" },
  { key: "afternoon", label: "Afternoon & evening" },
  { key: "night", label: "Night" },
];
const MOODS = { 1: ["mad", "Mad"], 2: ["upset", "Upset"], 3: ["neutral", "Okay"], 4: ["happy", "Happy"], 5: ["great", "Great"] };
const faceSrc = (v) => `/img/${MOODS[v][0]}${v}.png`;

const $ = (id) => document.getElementById(id);
const grid = $("cal-grid");
const pop = $("cal-pop");
const wrap = $("cal-wrap");
const canHover = matchMedia("(hover: hover) and (pointer: fine)");

const state = { month: null, today: null, earliest: null, byDate: {}, focusDate: null, popDate: null, pinned: false };

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) el.append(c);
  return el;
}

// Dates as YYYY-MM-DD strings; arithmetic at noon UTC so the day never shifts.
const asDate = (iso) => new Date(`${iso}T12:00:00Z`);
const iso = (d) => d.toISOString().slice(0, 10);
function addDays(day, n) { const d = asDate(day); d.setUTCDate(d.getUTCDate() + n); return iso(d); }
function monthStart(month) { return `${month}-01`; }
function monthEnd(month) {
  const [y, m] = month.split("-").map(Number);
  return iso(new Date(Date.UTC(y, m, 0, 12)));
}
function addMonths(month, n) {
  const [y, m] = month.split("-").map(Number);
  return iso(new Date(Date.UTC(y, m - 1 + n, 1, 12))).slice(0, 7);
}
const fmt = (day, opts) => asDate(day).toLocaleDateString(undefined, { ...opts, timeZone: "UTC" });

function showError(message) { $("cal-error").textContent = message || ""; }

// --- Month grid -------------------------------------------------------------------------------

function dayLabel(day, entries) {
  const parts = SLOTS.map((s) => {
    const e = entries[s.key];
    return `${s.label}: ${e ? MOODS[e.mood][1] : "not logged"}`;
  });
  return `${fmt(day, { weekday: "long", day: "numeric", month: "long" })}. ${parts.join(", ")}.`;
}

function renderMonth() {
  const start = monthStart(state.month);
  const end = monthEnd(state.month);
  $("cal-month").textContent = fmt(start, { month: "long", year: "numeric" });
  $("cal-prev").disabled = end < state.earliest;
  $("cal-next").disabled = state.month >= state.today.slice(0, 7);

  // Stats: average of every check-in this month, and how many days have at least one.
  const all = Object.values(state.byDate).flatMap((d) => Object.values(d));
  const days = Object.keys(state.byDate).length;
  const avgEl = $("cal-avg");
  const avgFace = $("cal-avg-face");
  if (all.length) {
    const avg = all.reduce((sum, e) => sum + e.mood, 0) / all.length;
    const nearest = Math.min(5, Math.max(1, Math.round(avg)));
    avgEl.textContent = `${avg.toFixed(1)} of 5 (${MOODS[nearest][1].toLowerCase()})`;
    avgFace.src = faceSrc(nearest);
    avgFace.hidden = false;
  } else {
    avgEl.textContent = "No check-ins yet";
    avgFace.hidden = true;
  }
  const inMonth = Math.min(Number(end.slice(8)), state.month === state.today.slice(0, 7) ? Number(state.today.slice(8)) : 99);
  $("cal-days").textContent = `${days} of ${inMonth} day${inMonth === 1 ? "" : "s"}`;

  // Monday-first grid with blank cells before the 1st.
  const lead = (asDate(start).getUTCDay() + 6) % 7;
  const cells = [];
  for (let i = 0; i < lead; i++) cells.push(h("li", { class: "cal__day cal__day--blank", "aria-hidden": "true" }));
  for (let day = start; day <= end; day = addDays(day, 1)) cells.push(renderDay(day));
  grid.replaceChildren(...cells);

  if (!state.focusDate || state.focusDate.slice(0, 7) !== state.month) {
    state.focusDate = state.month === state.today.slice(0, 7) ? state.today : start;
  }
  setRoving(state.focusDate);
}

function renderDay(day) {
  const entries = state.byDate[day] || {};
  const future = day > state.today;
  const logged = Object.keys(entries).length > 0;
  const marks = h("span", { class: "cal__marks", "aria-hidden": "true" },
    SLOTS.map((s) => {
      const e = entries[s.key];
      if (!e) return h("span", { class: "cal__mark cal__mark--empty" });
      return h("span", { class: `cal__mark cal__mark--m${e.mood}` },
        h("img", { src: faceSrc(e.mood), alt: "", width: 20, height: 20, loading: "lazy" }));
    }),
  );
  const button = h("button", {
    type: "button",
    class: `cal__btn${day === state.today ? " cal__btn--today" : ""}${logged ? " cal__btn--logged" : ""}`,
    "data-date": day,
    tabindex: "-1",
    "aria-label": future ? `${fmt(day, { weekday: "long", day: "numeric", month: "long" })}, still to come` : dayLabel(day, entries),
    "aria-haspopup": future ? null : "dialog",
    "aria-current": day === state.today ? "date" : null,
    disabled: future,
  },
    h("span", { class: "cal__num", text: String(Number(day.slice(8))) }),
    future ? null : marks,
  );
  return h("li", { class: "cal__day" }, button);
}

function dayButton(day) { return grid.querySelector(`[data-date="${day}"]`); }

// Only one day is in the Tab order; arrow keys move between days.
function setRoving(day) {
  for (const b of grid.querySelectorAll(".cal__btn")) b.tabIndex = -1;
  const target = dayButton(day) || grid.querySelector(".cal__btn:not([disabled])");
  if (target) { target.tabIndex = 0; state.focusDate = target.dataset.date; }
  return target;
}

// --- Popover ----------------------------------------------------------------------------------

function openPop(day, { pinned = false, focus = false } = {}) {
  const button = dayButton(day);
  if (!button || button.disabled) return;
  const entries = state.byDate[day] || {};
  state.popDate = day;
  state.pinned = pinned;

  const editHref = day === state.today ? "/today" : `/today?date=${day}`;
  const canEdit = day >= state.earliest;
  pop.replaceChildren(
    h("div", { class: "cal__pop-head" },
      h("h3", { id: "cal-pop-title", text: fmt(day, { weekday: "long", day: "numeric", month: "long" }) }),
      h("button", { type: "button", class: "cal__pop-close", "aria-label": "Close", onclick: () => closePop(true) }, "×"),
    ),
    h("ul", { class: "cal__pop-slots" }, SLOTS.map((s) => {
      const e = entries[s.key];
      return h("li", { class: `cal__pop-slot${e ? "" : " cal__pop-slot--empty"}` },
        e ? h("img", { class: "cal__pop-face", src: faceSrc(e.mood), alt: "", width: 40, height: 40 })
          : h("span", { class: "cal__pop-face cal__pop-face--empty", "aria-hidden": "true" }),
        h("div", { class: "cal__pop-body" },
          h("p", { class: "cal__pop-slotname" }, h("strong", { text: s.label }), e ? ` · ${MOODS[e.mood][1]}` : " · not logged"),
          e?.note ? h("p", { class: "cal__pop-note", text: e.note }) : null,
          e?.tags.length ? h("ul", { class: "cal__pop-tags", "aria-label": "Tags" },
            e.tags.map((t) => h("li", { text: t.name }))) : null,
        ),
      );
    })),
    canEdit ? h("a", { class: "btn btn--honey btn--small cal__pop-edit", href: editHref },
      Object.keys(entries).length ? "Edit this day" : "Log this day") : null,
  );
  pop.hidden = false;
  for (const b of grid.querySelectorAll("[aria-expanded]")) b.removeAttribute("aria-expanded");
  button.setAttribute("aria-expanded", "true");
  button.setAttribute("aria-controls", "cal-pop");
  place(button);
  if (focus) pop.querySelector(".cal__pop-edit, .cal__pop-close")?.focus();
}

function closePop(returnFocus = false) {
  if (pop.hidden) return;
  const day = state.popDate;
  pop.hidden = true;
  state.popDate = null;
  state.pinned = false;
  const b = day && dayButton(day);
  if (b) b.removeAttribute("aria-expanded");
  if (returnFocus && b) b.focus();
}

// Next to the day on wide screens; on phones CSS turns it into a sheet at the bottom.
function place(button) {
  pop.style.left = pop.style.top = "";
  if (matchMedia("(max-width: 39.99rem)").matches) return;
  const w = wrap.getBoundingClientRect();
  const b = button.getBoundingClientRect();
  const pw = pop.offsetWidth;
  const ph = pop.offsetHeight;
  let left = b.left - w.left + b.width / 2 - pw / 2;
  left = Math.max(0, Math.min(left, w.width - pw));
  let top = b.bottom - w.top + 6;
  // Flip above the day if it would run off the bottom of the window.
  if (b.bottom + 6 + ph > window.innerHeight && b.top - ph - 6 > 0) top = b.top - w.top - ph - 6;
  pop.style.left = `${left}px`;
  pop.style.top = `${top}px`;
}

// --- Events -----------------------------------------------------------------------------------

let hideTimer = null;
const cancelHide = () => { clearTimeout(hideTimer); hideTimer = null; };
const hideSoon = () => { cancelHide(); hideTimer = setTimeout(() => { if (!state.pinned) closePop(); }, 180); };

grid.addEventListener("click", (e) => {
  const b = e.target.closest(".cal__btn");
  if (!b || b.disabled) return;
  setRoving(b.dataset.date);
  if (state.popDate === b.dataset.date && state.pinned) { closePop(); return; }
  // Keyboard (detail 0) moves focus into the popover; mouse and touch leave it on the day.
  openPop(b.dataset.date, { pinned: true, focus: e.detail === 0 });
});

grid.addEventListener("mouseover", (e) => {
  if (!canHover.matches || state.pinned) return;
  const b = e.target.closest(".cal__btn");
  if (!b || b.disabled) return;
  cancelHide();
  if (state.popDate !== b.dataset.date) openPop(b.dataset.date);
});
grid.addEventListener("mouseleave", () => { if (canHover.matches) hideSoon(); });
pop.addEventListener("mouseenter", cancelHide);
pop.addEventListener("mouseleave", () => { if (canHover.matches) hideSoon(); });

grid.addEventListener("keydown", async (e) => {
  const b = e.target.closest(".cal__btn");
  if (!b) return;
  const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
  let target = null;
  if (e.key in moves) target = addDays(b.dataset.date, moves[e.key]);
  else if (e.key === "Home") target = addDays(b.dataset.date, -((asDate(b.dataset.date).getUTCDay() + 6) % 7));
  else if (e.key === "End") target = addDays(b.dataset.date, 6 - ((asDate(b.dataset.date).getUTCDay() + 6) % 7));
  else if (e.key === "PageUp") target = `${addMonths(state.month, -1)}-01`;
  else if (e.key === "PageDown") target = `${addMonths(state.month, 1)}-01`;
  else if (e.key === "Escape") { closePop(true); return; }
  if (!target) return;
  e.preventDefault();
  if (target > state.today) target = state.today;
  if (target.slice(0, 7) !== state.month) {
    if (target.slice(0, 7) < state.earliest.slice(0, 7)) return;
    state.focusDate = target;
    await showMonth(target.slice(0, 7));
  }
  const next = setRoving(target);
  closePop();
  next?.focus();
});

pop.addEventListener("keydown", (e) => { if (e.key === "Escape") closePop(true); });
document.addEventListener("click", (e) => {
  if (!pop.hidden && !pop.contains(e.target) && !e.target.closest(".cal__btn")) closePop();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !pop.hidden) closePop(true); });
window.addEventListener("resize", () => { if (state.popDate) place(dayButton(state.popDate)); });

$("cal-prev").addEventListener("click", () => go(addMonths(state.month, -1)));
$("cal-next").addEventListener("click", () => go(addMonths(state.month, 1)));
window.addEventListener("popstate", () => showMonth(requestedMonth() || state.today.slice(0, 7)));

// --- Loading ----------------------------------------------------------------------------------

function go(month) {
  history.pushState({ month }, "", month === state.today.slice(0, 7) ? "/calendar" : `/calendar?month=${month}`);
  showMonth(month);
}

async function showMonth(month) {
  showError("");
  closePop();
  try {
    const data = await api.get(`/entries?from=${monthStart(month)}&to=${monthEnd(month)}`);
    state.today = data.today;
    state.earliest = data.earliest;
    state.month = month > data.today.slice(0, 7) ? data.today.slice(0, 7) : month;
    state.byDate = {};
    for (const e of data.entries) (state.byDate[e.date] ??= {})[e.slot] = e;
    renderMonth();
  } catch (e) {
    showError(e.message);
  }
}

function requestedMonth() {
  const m = new URLSearchParams(location.search).get("month");
  return m && /^\d{4}-(0[1-9]|1[0-2])$/.test(m) ? m : null;
}

await session;
// The server knows the user's own "today"; ask for it first if no month is in the address.
let month = requestedMonth();
if (!month) {
  const probe = await api.get("/entries?from=2000-01-01&to=2000-01-01").catch(() => null);
  month = (probe?.today ?? iso(new Date())).slice(0, 7);
}
await showMonth(month);
