// Today page: the three check-ins (morning, afternoon & evening, night) for one day.
// /today shows today; /today?date=YYYY-MM-DD shows an earlier day (backfill).
import { api } from "../api.js";
import { session } from "../layout.js";

const SLOTS = [
  { key: "morning", label: "Morning", hint: "How did the day start?" },
  { key: "afternoon", label: "Afternoon & evening", hint: "How was the middle of the day?" },
  { key: "night", label: "Night", hint: "How are you winding down?" },
];
const MOODS = [
  { value: 1, name: "mad", label: "Mad" },
  { value: 2, name: "upset", label: "Upset" },
  { value: 3, name: "neutral", label: "Okay" },
  { value: 4, name: "happy", label: "Happy" },
  { value: 5, name: "great", label: "Great" },
];
const CATEGORY_LABELS = { activity: "Activity", food: "Food & drink", social: "Social", sleep: "Sleep", other: "Other" };
const NOTE_MAX = 2000;

const state = {
  date: null, today: null, earliest: null,
  tags: [], categories: [],
  hasArea: false,     // the user has set an area in Settings (needed for the map)
  lastPublic: false,  // public/private choice on the most recently saved check-in, preselected on new ones
  entries: {},   // slot -> entry from the API
  drafts: {},    // slot -> { mood, note, tagIds: Set }
  editing: {},   // slot -> true while the form is open
  addingTag: {}, // slot -> true while the "add tag" form is open
};

const $ = (id) => document.getElementById(id);
const slotsEl = $("slots");
const errorEl = $("today-error");
const statusEl = $("today-status");

// Small DOM builder. Text always goes in as text, never as HTML.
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

const mood = (v) => MOODS.find((m) => m.value === v);
const faceSrc = (v) => `/img/${mood(v).name}${v}.png`;

// Dates are plain YYYY-MM-DD strings; do arithmetic at noon UTC so time zones never shift the day.
function addDays(iso, n) {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
function longDate(iso) {
  return new Date(`${iso}T12:00:00Z`).toLocaleDateString(undefined, {
    weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  });
}

function currentSlot() {
  const hour = new Date().getHours();
  if (hour >= 4 && hour < 12) return "morning";
  if (hour >= 12 && hour < 18) return "afternoon";
  return "night";
}

function showError(message) { errorEl.textContent = message || ""; }
function announce(message) { statusEl.textContent = message; }

function draftFrom(entry) {
  return {
    mood: entry?.mood ?? null,
    note: entry?.note ?? "",
    tagIds: new Set((entry?.tags ?? []).map((t) => t.id)),
    isPublic: entry ? entry.is_public : state.lastPublic,
  };
}

// --- Rendering --------------------------------------------------------------------------------

function render() {
  const isToday = state.date === state.today;
  $("today-heading").textContent = isToday ? "Today" : "Catching up";
  $("today-date").textContent = isToday
    ? `${longDate(state.date)}. Pick a face for each part of the day.`
    : `${longDate(state.date)}. Filling in an earlier day.`;
  const input = $("day-input");
  input.value = state.date;
  input.max = state.today;
  input.min = state.earliest;
  $("day-prev").disabled = state.date <= state.earliest;
  $("day-next").disabled = state.date >= state.today;
  $("day-today").hidden = isToday;

  slotsEl.replaceChildren(...SLOTS.map((s) => renderCard(s, isToday && s.key === currentSlot())));
}

function renderCard(slot, isNow) {
  const entry = state.entries[slot.key];
  const editing = !entry || state.editing[slot.key];
  const headingId = `slot-${slot.key}-title`;
  const card = h("li", {
    class: `card slot${isNow ? " slot--now" : ""}${entry ? " slot--saved" : ""}`,
    id: `slot-${slot.key}`,
    "aria-labelledby": headingId,
  });
  const head = h("div", { class: "slot__head" },
    h("h2", { id: headingId, text: slot.label }),
    entry?.is_public && !editing
      ? h("span", { class: "slot__public", title: "Shared with the busy bees" }, "Public",
          h("span", { class: "visually-hidden", text: ": shared anonymously" }))
      : null,
    isNow ? h("span", { class: "slot__now", text: "Now" }) : null,
  );
  card.append(head, editing ? renderForm(slot, entry) : renderSaved(slot, entry));
  return card;
}

function renderSaved(slot, entry) {
  const m = mood(entry.mood);
  return h("div", { class: "slot__saved" },
    h("div", { class: "slot__saved-mood" },
      h("img", { class: "slot__saved-face", src: faceSrc(entry.mood), alt: "", width: 72, height: 72 }),
      h("p", { class: "slot__saved-label", text: m.label }),
    ),
    entry.note ? h("p", { class: "slot__note", text: entry.note }) : h("p", { class: "slot__note slot__note--empty", text: "No note." }),
    entry.tags.length
      ? h("ul", { class: "chips chips--static", "aria-label": "Tags" },
          entry.tags.map((t) => h("li", { class: "chip chip--static", text: t.name })))
      : null,
    h("button", {
      type: "button", class: "btn btn--ghost btn--small slot__edit",
      "aria-label": `Edit ${slot.label.toLowerCase()}`,
      onclick: () => {
        state.editing[slot.key] = true;
        state.drafts[slot.key] = draftFrom(entry);
        rerender(slot.key, `#slot-${slot.key} input[name="mood-${slot.key}"]:checked`);
      },
    }, "Edit"),
  );
}

function renderForm(slot, entry) {
  const draft = state.drafts[slot.key] ??= draftFrom(entry);
  const form = h("form", { class: "slot__form", novalidate: true });
  form.addEventListener("submit", (e) => { e.preventDefault(); save(slot, form); });

  // Faces: a radio group, so arrow keys move between them.
  const faces = h("fieldset", { class: "mood-picker" },
    h("legend", { class: "mood-picker__legend", text: slot.hint }),
    h("div", { class: "mood-picker__faces" },
      MOODS.map((m) => {
        const id = `mood-${slot.key}-${m.value}`;
        return h("label", { class: "mood-option", for: id },
          h("input", {
            type: "radio", id, name: `mood-${slot.key}`, value: m.value, class: "visually-hidden",
            checked: draft.mood === m.value,
            onchange: () => { draft.mood = m.value; form.querySelector(".slot__mood-error").textContent = ""; },
          }),
          h("img", { src: faceSrc(m.value), alt: "", width: 56, height: 56 }),
          h("span", { class: "mood-option__label", text: m.label }),
        );
      }),
    ),
    h("p", { class: "field__error slot__mood-error", role: "alert" }),
  );

  const noteId = `note-${slot.key}`;
  const counter = h("span", { class: "field__hint slot__count", "aria-live": "polite" });
  const updateCount = () => {
    const left = NOTE_MAX - draft.note.length;
    counter.textContent = left < 200 ? `${left} characters left` : "";
  };
  const note = h("textarea", {
    id: noteId, class: "input slot__textarea", rows: 3, maxlength: NOTE_MAX,
    placeholder: "What's on your mind? (optional)",
    oninput: (e) => { draft.note = e.target.value; updateCount(); },
  });
  note.value = draft.note;
  updateCount();
  const noteField = h("div", { class: "field" },
    h("label", { for: noteId, text: "Note" }), note, counter);

  const actions = h("div", { class: "slot__actions" },
    h("button", { type: "submit", class: "btn btn--honey" }, entry ? "Save changes" : "Save"),
    entry ? h("button", {
      type: "button", class: "btn btn--ghost",
      onclick: () => {
        delete state.editing[slot.key];
        delete state.drafts[slot.key];
        delete state.addingTag[slot.key];
        rerender(slot.key, `#slot-${slot.key} .slot__edit`);
      },
    }, "Cancel") : null,
    entry ? h("button", {
      type: "button", class: "link-button slot__remove",
      onclick: () => remove(slot),
    }, "Remove") : null,
  );

  form.append(faces, noteField, renderTags(slot, entry, draft), renderSharing(slot, draft), actions);
  return form;
}

// Private / public: a two-option radio group, so arrow keys switch between them.
function renderSharing(slot, draft) {
  const hintId = `share-${slot.key}-hint`;
  const option = (value, title) => {
    const id = `share-${slot.key}-${value ? "public" : "private"}`;
    return h("label", { class: "share-option", for: id },
      h("input", {
        type: "radio", id, name: `share-${slot.key}`, class: "share-option__input",
        value: value ? "public" : "private", checked: draft.isPublic === value,
        onchange: () => { draft.isPublic = value; draft.shareChosen = true; },
      }),
      h("span", { class: "share-option__title", text: title }),
    );
  };
  const hint = state.hasArea
    ? h("p", { class: "field__hint share__hint", id: hintId,
        text: "Public: your face and note appear anonymously on the What's buzzing map near your area "
          + "(city or state, never your exact spot) and count toward Community trends. Private stays only yours." })
    : h("p", { class: "field__hint share__hint", id: hintId },
        "Public check-ins only count toward global Community trends, and won't appear on the What's buzzing map "
          + "until you ",
        h("a", { href: "/settings#area-heading", text: "set your area in Settings" }),
        ". Private stays only yours.");
  return h("fieldset", { class: "share", "aria-describedby": hintId },
    h("legend", { class: "share__legend", text: "Who sees this?" }),
    h("div", { class: "share__options" },
      option(false, "Private, just me"),
      option(true, "Share with the busy bees"),
    ),
    hint,
  );
}

function renderTags(slot, entry, draft) {
  // Active tags, plus any archived tag already on this entry (so editing doesn't drop it).
  const archivedOnEntry = (entry?.tags ?? []).filter((t) => t.archived);
  const all = [...state.tags, ...archivedOnEntry.filter((t) => !state.tags.some((x) => x.id === t.id))];
  const groups = state.categories
    .map((cat) => ({ cat, tags: all.filter((t) => t.category === cat) }))
    .filter((g) => g.tags.length);

  const box = h("fieldset", { class: "tag-picker" }, h("legend", { text: "Tags" }));
  for (const g of groups) {
    box.append(h("div", { class: "tag-group" },
      h("p", { class: "tag-group__name", text: CATEGORY_LABELS[g.cat] || g.cat }),
      h("ul", { class: "chips" }, g.tags.map((t) => {
        const id = `tag-${slot.key}-${t.id}`;
        return h("li", {},
          h("input", {
            type: "checkbox", id, class: "chip__input", value: t.id, checked: draft.tagIds.has(t.id),
            onchange: (e) => { if (e.target.checked) draft.tagIds.add(t.id); else draft.tagIds.delete(t.id); },
          }),
          h("label", { class: "chip", for: id, text: t.archived ? `${t.name} (archived)` : t.name }),
        );
      })),
    ));
  }
  box.append(state.addingTag[slot.key] ? renderAddTag(slot, draft) : h("button", {
    type: "button", class: "link-button tag-picker__add",
    onclick: () => { state.addingTag[slot.key] = true; rerender(slot.key, `#newtag-${slot.key}`); },
  }, "+ add tag"));
  return box;
}

function renderAddTag(slot, draft) {
  const nameId = `newtag-${slot.key}`;
  const catId = `newtag-cat-${slot.key}`;
  const nameInput = h("input", { id: nameId, class: "input", maxlength: 40, autocomplete: "off", placeholder: "e.g. went swimming" });
  const catSelect = h("select", { id: catId, class: "input" },
    state.categories.map((c) => h("option", { value: c, text: CATEGORY_LABELS[c] || c })));
  catSelect.value = "other";
  const err = h("p", { class: "field__error", role: "alert" });
  const add = async () => {
    const name = nameInput.value.trim();
    if (!name) { err.textContent = "Type a name for the tag."; nameInput.focus(); return; }
    try {
      const { tag } = await api.post("/tags", { name, category: catSelect.value });
      if (!state.tags.some((t) => t.id === tag.id)) state.tags.push(tag);
      state.tags.sort((a, b) => a.name.localeCompare(b.name));
      draft.tagIds.add(tag.id);
      delete state.addingTag[slot.key];
      announce(`Added tag ${tag.name}.`);
      rerenderForms(`#tag-${slot.key}-${tag.id}`);
    } catch (e) {
      err.textContent = e.message;
    }
  };
  nameInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); add(); }
    if (e.key === "Escape") { delete state.addingTag[slot.key]; rerender(slot.key, `#slot-${slot.key} .tag-picker__add`); }
  });
  return h("div", { class: "new-tag" },
    h("div", { class: "new-tag__fields" },
      h("div", { class: "field" }, h("label", { for: nameId, text: "New tag" }), nameInput),
      h("div", { class: "field" }, h("label", { for: catId, text: "Group" }), catSelect),
    ),
    err,
    h("div", { class: "slot__actions" },
      h("button", { type: "button", class: "btn btn--small", onclick: add }, "Add tag"),
      h("button", {
        type: "button", class: "btn btn--ghost btn--small",
        onclick: () => { delete state.addingTag[slot.key]; rerender(slot.key, `#slot-${slot.key} .tag-picker__add`); },
      }, "Cancel"),
    ),
  );
}

// Redraw one card and put focus somewhere sensible.
function rerender(slotKey, focusSelector) {
  const slot = SLOTS.find((s) => s.key === slotKey);
  const isNow = state.date === state.today && slotKey === currentSlot();
  $(`slot-${slotKey}`).replaceWith(renderCard(slot, isNow));
  if (focusSelector) document.querySelector(focusSelector)?.focus();
}

// A new tag shows up in every open form; focus lands in the one that added it.
function rerenderForms(focusSelector) {
  for (const s of SLOTS) if (!state.entries[s.key] || state.editing[s.key]) rerender(s.key);
  document.querySelector(focusSelector)?.focus();
}

// --- Saving -----------------------------------------------------------------------------------

async function save(slot, form) {
  const draft = state.drafts[slot.key];
  showError("");
  if (!draft.mood) {
    form.querySelector(".slot__mood-error").textContent = "Pick a face first.";
    form.querySelector(`input[name="mood-${slot.key}"]`).focus();
    return;
  }
  const button = form.querySelector('button[type="submit"]');
  button.setAttribute("aria-busy", "true");
  button.disabled = true;
  try {
    const { entry } = await api.post("/entries", {
      date: state.date, slot: slot.key, mood: draft.mood, note: draft.note, tag_ids: [...draft.tagIds],
      is_public: draft.isPublic,
    });
    state.entries[slot.key] = entry;
    state.lastPublic = entry.is_public;
    delete state.editing[slot.key];
    delete state.drafts[slot.key];
    delete state.addingTag[slot.key];
    announce(`${slot.label} saved${entry.is_public ? ", shared with the busy bees" : ", private"}.`);
    rerender(slot.key, `#slot-${slot.key} .slot__edit`);
    // Other new check-ins on the page follow the latest choice, unless one was already picked there.
    for (const s of SLOTS) {
      const other = state.drafts[s.key];
      if (s.key !== slot.key && !state.entries[s.key] && other && !other.shareChosen && other.isPublic !== entry.is_public) {
        other.isPublic = entry.is_public;
        rerender(s.key);
      }
    }
  } catch (e) {
    showError(e.message);
    button.removeAttribute("aria-busy");
    button.disabled = false;
  }
}

async function remove(slot) {
  const entry = state.entries[slot.key];
  if (!entry || !confirm(`Remove your ${slot.label.toLowerCase()} check-in for this day?`)) return;
  showError("");
  try {
    await api.delete(`/entries/${entry.id}`);
    delete state.entries[slot.key];
    delete state.editing[slot.key];
    delete state.drafts[slot.key];
    announce(`${slot.label} removed.`);
    rerender(slot.key, `#slot-${slot.key} input[name="mood-${slot.key}"]`);
  } catch (e) {
    showError(e.message);
  }
}

// --- Loading ----------------------------------------------------------------------------------

function go(date) {
  const url = date === state.today ? "/today" : `/today?date=${date}`;
  history.pushState({ date }, "", url);
  load(date);
}

async function load(date) {
  showError("");
  try {
    const first = await api.get(`/entries?from=${date}&to=${date}`);
    state.today = first.today;
    state.earliest = first.earliest;
    state.lastPublic = first.last_is_public === true;
    // Keep the date within what can be logged.
    let target = date;
    if (target > state.today) target = state.today;
    if (target < state.earliest) target = state.earliest;
    const data = target === date ? first : await api.get(`/entries?from=${target}&to=${target}`);
    state.date = target;
    state.entries = Object.fromEntries(data.entries.map((e) => [e.slot, e]));
    state.drafts = {};
    state.editing = {};
    state.addingTag = {};
    render();
  } catch (e) {
    showError(e.message);
  }
}

function requestedDate() {
  const d = new URLSearchParams(location.search).get("date");
  return d && /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : null;
}

const user = await session;
state.hasArea = Boolean(user?.location);
const tagData = await api.get("/tags").catch((e) => { showError(e.message); return { tags: [], categories: [] }; });
state.tags = tagData.tags;
state.categories = tagData.categories;

$("day-prev").addEventListener("click", () => go(addDays(state.date, -1)));
$("day-next").addEventListener("click", () => go(addDays(state.date, 1)));
$("day-input").addEventListener("change", (e) => { if (e.target.value) go(e.target.value); });
$("day-today").addEventListener("click", (e) => { e.preventDefault(); go(state.today); });
window.addEventListener("popstate", () => load(requestedDate() || state.today));

// Without a date in the address, "today" comes from the server (the user's own time zone).
await load(requestedDate() || "9999-12-31");

// Arriving from the dashboard with #slot-morning (etc.): the cards are drawn by script, so the browser
// couldn't jump there itself. Scroll to that check-in and put the keyboard on its first face.
const target = /^#slot-(morning|afternoon|night)$/.test(location.hash) && document.querySelector(location.hash);
if (target) {
  target.scrollIntoView({ block: "start" });
  target.querySelector("input, button")?.focus({ preventScroll: true });
}
