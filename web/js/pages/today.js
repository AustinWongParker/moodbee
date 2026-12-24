// Today page: the three check-ins (morning, afternoon & evening, night) for one day.
// /today shows today; /today?date=YYYY-MM-DD shows an earlier day (backfill).
import { api } from "../api.js";
import { session } from "../layout.js";
import { isLateNight, slotAt } from "../slots.js";
import { offerDeviceZone } from "../tz-prompt.js";
import "../title-bee.js";

const SLOTS = [
  { key: "morning", label: "Morning", hint: "How did the day start?" },
  { key: "afternoon", label: "Afternoon", hint: "How was the afternoon and evening?" },
  { key: "night", label: "Night", hint: "How are you winding down?" },
];
// Same icons as the dashboard: sunrise, sun, moon (fixed markup, no user data).
const SLOT_ICON = {
  morning: '<path d="M4 18h16M7 18a5 5 0 0 1 10 0M12 7v3M5.6 10.6l1.8 1.8M18.4 10.6l-1.8 1.8M3 14.5h2M19 14.5h2"/>',
  afternoon: '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M3 12h2M19 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  night: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
};
// The slot's icon; once that check-in is saved it glows and gets a tick, so "done" shows at a glance.
const TICK = '<path d="M5 12.5l4.5 4.5L19 7.5"/>';
function doneIcon(slotKey, done) {
  const icon = svgIcon(SLOT_ICON[slotKey], `slot__toggle-icon${done ? " slot__toggle-icon--done" : ""}`);
  if (done) icon.append(svgIcon(TICK, "slot__tick"));
  return icon;
}
function svgIcon(paths, className) {
  const span = document.createElement("span");
  span.className = className;
  span.setAttribute("aria-hidden", "true");
  span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
    stroke-linejoin="round">${paths}</svg>`;
  return span;
}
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
  aiNotes: false,     // AI summaries are on (Settings), so notes are also read for the user's own summary
  lastPublic: false,  // public/private choice on the most recently saved check-in, preselected on new ones
  entries: {},   // slot -> entry from the API
  drafts: {},    // slot -> { mood, note, tagIds: Set }
  editing: {},   // slot -> true while the form is open
  addingTag: {}, // slot -> true while the "add tag" form is open
  ideas: null,   // tag ideas from GET /api/tag-ideas, fetched the first time someone asks for them
  ideasAt: {},   // slot -> where that card is in the ideas list while its "Need ideas?" panel is open
  open: {},      // slot -> true/false once the user opens or folds a card; otherwise the clock decides
  shownSlot: null, // the part of the day (device clock) the cards were last arranged for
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

// The part of the day on the clock of the account's time zone, the one the server's "today" uses (js/slots.js).
let accountZone = null;
const currentSlot = () => slotAt(new Date(), accountZone);
const lateNight = () => isLateNight(new Date(), accountZone);
// The day whose check-in is happening now: today, except from midnight to 3:59am, when it's still last night.
function activeDay() {
  return lateNight() ? addDays(state.today, -1) : state.today;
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
  const isActive = state.date === activeDay();   // the day whose check-in is happening now
  const lastNight = isActive && !isToday;         // after midnight, before 4am
  const todayTitle = $("today-heading");
  (todayTitle.querySelector(".title-bee__words") || todayTitle).textContent = lastNight ? "Tonight" : isToday ? "Today" : "Catching up";
  $("today-date").textContent = lastNight
    ? `${longDate(state.date)}. It's after midnight, so this is still that night's check-in.`
    : isToday
      ? `${longDate(state.date)}. Pick a face for each part of the day.`
      : `${longDate(state.date)}. Filling in an earlier day.`;
  const input = $("day-input");
  input.value = state.date;
  input.max = state.today;
  input.min = state.earliest;
  $("day-prev").disabled = state.date <= state.earliest;
  $("day-next").disabled = state.date >= state.today;
  $("day-today").hidden = isToday;

  state.shownSlot = currentSlot();
  slotsEl.replaceChildren(...SLOTS.map((s) => renderCard(s, isActive && s.key === state.shownSlot)));
}

// When the page loads (or the day or the part of the day changes), exactly one card is open: the one for the
// device's clock, on whatever day is shown (8pm opens Night). After that, the user's own open/fold choices win,
// and a saved check-in they chose to edit stays open.
function isOpen(slotKey) {
  if (state.open[slotKey] !== undefined) return state.open[slotKey];
  if (state.editing[slotKey] && state.entries[slotKey]) return true;
  return slotKey === currentSlot();
}

function toggle(slotKey) {
  state.open[slotKey] = !isOpen(slotKey);
  rerender(slotKey, `#slot-${slotKey}-toggle`);
}

function renderCard(slot, isNow) {
  const entry = state.entries[slot.key];
  const editing = !entry || state.editing[slot.key];
  const open = isOpen(slot.key);
  const headingId = `slot-${slot.key}-title`;
  const bodyId = `slot-${slot.key}-body`;
  const card = h("li", {
    class: `card slot${isNow ? " slot--now" : ""}${entry ? " slot--saved" : ""}${open ? "" : " slot--folded"}`,
    id: `slot-${slot.key}`,
    "aria-labelledby": headingId,
  });
  // Folded, the header still says how that check-in went: its face and mood. Nothing for an empty one (no
  // Done pill already says so); the empty span keeps the chevron on the right.
  const status = entry
    ? h("span", { class: "slot__toggle-status" },
        h("img", { class: "slot__toggle-face", src: faceSrc(entry.mood), alt: "", width: 28, height: 28 }),
        h("span", { text: mood(entry.mood).label }))
    : h("span", { class: "slot__toggle-status", "aria-hidden": "true" });
  const toggleBtn = h("button", {
    class: "slot__toggle", type: "button", id: `slot-${slot.key}-toggle`,
    "aria-expanded": open ? "true" : "false", "aria-controls": bodyId, onclick: () => toggle(slot.key),
  },
    doneIcon(slot.key, Boolean(entry)),
    h("span", { class: "slot__toggle-label", text: slot.label }),
    entry ? h("span", { class: "slot__done", text: "Done" }) : null,
    isNow ? h("span", { class: "slot__now", text: "Now" }) : null,
    entry?.is_public && !editing
      ? h("span", { class: "slot__public", title: "Shared with the busy bees" }, "Public",
          h("span", { class: "visually-hidden", text: ": shared anonymously" }))
      : null,
    status,
    svgIcon('<path d="M6 9l6 6 6-6"/>', "slot__toggle-chevron"),
  );
  const head = h("h2", { class: "slot__head", id: headingId }, toggleBtn);
  const body = h("div", { class: "slot__body", id: bodyId, hidden: !open },
    editing ? renderForm(slot, entry) : renderSaved(slot, entry));
  card.append(head, body);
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

// With AI summaries turned on (Settings), notes are also read for the user's own summary when they ask for one.
const privateLine = () => (state.aiNotes
  ? "Private stays only yours, though your notes are also used for your AI summary when you ask for one."
  : "Private stays only yours.");

// Private / public: a two-option radio group, so arrow keys switch between them.
function renderSharing(slot, draft) {
  const hintId = `share-${slot.key}-hint`;
  const option = (value, title, emoji = "") => {
    const id = `share-${slot.key}-${value ? "public" : "private"}`;
    return h("label", { class: "share-option", for: id },
      h("input", {
        type: "radio", id, name: `share-${slot.key}`, class: "share-option__input",
        value: value ? "public" : "private", checked: draft.isPublic === value,
        onchange: () => { draft.isPublic = value; draft.shareChosen = true; },
      }),
      h("span", { class: "share-option__title" },
        ...(emoji ? [h("span", { "aria-hidden": "true", text: `${emoji} ` })] : []), title),
    );
  };
  const hint = state.hasArea
    ? h("p", { class: "field__hint share__hint", id: hintId,
        text: "Public: your face and note appear anonymously on the Heat Map near your area "
          + `(city or state, never your exact spot) and count toward Community trends. ${privateLine()}` })
    : h("p", { class: "field__hint share__hint", id: hintId },
        "Public check-ins only count toward global Community trends, and won't appear on the Heat Map "
          + "until you ",
        h("a", { href: "/settings#area-heading", text: "set your area in Settings" }),
        `. ${privateLine()}`);
  return h("fieldset", { class: "share", "aria-describedby": hintId },
    h("legend", { class: "share__legend", text: "Who sees this?" }),
    h("div", { class: "share__options" },
      option(false, "Private, just me", "\u{1F512}"),
      option(true, "Share with the busy bees", "\u{1F41D}"),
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
  if (state.addingTag[slot.key]) box.append(renderAddTag(slot, draft));
  else {
    box.append(h("div", { class: "tag-picker__more" },
      h("button", {
        type: "button", class: "link-button tag-picker__add",
        onclick: () => { state.addingTag[slot.key] = true; rerender(slot.key, `#newtag-${slot.key}`); },
      }, "+ add tag"),
      slot.key in state.ideasAt ? null : h("button", {
        type: "button", class: "link-button tag-picker__ideas", "aria-expanded": "false",
        onclick: () => openIdeas(slot),
      }, h("span", { "aria-hidden": "true", text: "\u{1F4A1} " }), "Need ideas?"),
    ));
  }
  if (slot.key in state.ideasAt) box.append(renderIdeas(slot, draft));
  return box;
}

// "Need ideas?": a few tag ideas at a time. Tapping one creates that tag and ticks it on this check-in.
const IDEAS_AT_ONCE = 8;

async function openIdeas(slot) {
  if (!state.ideas) {
    try {
      state.ideas = (await api.get("/tag-ideas")).ideas;
    } catch (e) {
      showError(e.message);
      return;
    }
  }
  state.ideasAt[slot.key] = 0;
  rerender(slot.key, `#ideas-${slot.key} .chip--idea`);
}

function freshIdeas() {
  const have = new Set(state.tags.map((t) => t.name.toLowerCase()));
  return state.ideas.filter((i) => !have.has(i.name.toLowerCase()));
}

function renderIdeas(slot, draft) {
  const list = freshIdeas();
  const at = list.length ? state.ideasAt[slot.key] % list.length : 0;
  const shown = list.slice(at, at + IDEAS_AT_ONCE);
  const close = () => { delete state.ideasAt[slot.key]; rerender(slot.key, `#slot-${slot.key} .tag-picker__ideas`); };
  const pick = async (idea) => {
    try {
      const { tag } = await api.post("/tags", { name: idea.name, category: idea.category });
      if (!state.tags.some((t) => t.id === tag.id)) state.tags.push(tag);
      state.tags.sort((a, b) => a.name.localeCompare(b.name));
      draft.tagIds.add(tag.id);
      announce(`Added tag ${tag.name}.`);
      rerenderForms(`#ideas-${slot.key} .chip--idea`);
    } catch (e) {
      showError(e.message);
    }
  };
  return h("div", { class: "tag-ideas", id: `ideas-${slot.key}` },
    h("p", { class: "tag-ideas__title" }, "Tap an idea to add it as a tag."),
    shown.length
      ? h("ul", { class: "chips" }, shown.map((idea) => h("li", {},
        h("button", {
          type: "button", class: "chip chip--idea", onclick: () => pick(idea),
          "aria-label": `Add tag ${idea.name}${idea.popular ? ", popular with other bees" : ""}`,
        }, h("span", { "aria-hidden": "true", text: "+" }), idea.name,
        idea.popular ? h("span", { class: "chip__popular", "aria-hidden": "true", text: " \u{1F41D}" }) : null))))
      : h("p", { class: "tag-ideas__none" }, "You have all our ideas already. Add your own with \u201c+ add tag\u201d."),
    shown.some((i) => i.popular)
      ? h("p", { class: "tag-ideas__note" }, "\u{1F41D} Popular: 5 or more other bees use this tag.")
      : null,
    h("div", { class: "slot__actions" },
      list.length > IDEAS_AT_ONCE ? h("button", {
        type: "button", class: "btn btn--small",
        onclick: () => { state.ideasAt[slot.key] = at + IDEAS_AT_ONCE; rerender(slot.key, `#ideas-${slot.key} .chip--idea`); },
      }, "More ideas") : null,
      h("button", { type: "button", class: "btn btn--ghost btn--small", onclick: close }, "Done"),
    ),
  );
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
  const isNow = state.date === activeDay() && slotKey === currentSlot();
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
    // No date asked for, between midnight and 3:59am: the check-in happening now is last night's.
    if (date === LATEST && lateNight()) target = addDays(state.today, -1);
    const data = target === date ? first : await api.get(`/entries?from=${target}&to=${target}`);
    state.date = target;
    state.entries = Object.fromEntries(data.entries.map((e) => [e.slot, e]));
    state.drafts = {};
    state.editing = {};
    state.addingTag = {};
    state.open = {};
    if (arrivedFor) {  // arriving from the dashboard: open the one asked for, instead of the clock's one
      for (const s of SLOTS) state.open[s.key] = s.key === arrivedFor;
    }
    render();
  } catch (e) {
    showError(e.message);
  }
}

const LATEST = "9999-12-31";  // "no date asked for": the server answers with today

// Arriving from the dashboard with #slot-morning (etc.) opens that card, for this visit only: the link is taken
// out of the address at once, so reloading the page (or coming back to it later) opens the clock's card again.
let arrivedFor = /^#slot-(morning|afternoon|night)$/.exec(location.hash)?.[1] ?? null;
if (arrivedFor) history.replaceState(history.state, "", location.pathname + location.search);

function requestedDate() {
  const d = new URLSearchParams(location.search).get("date");
  return d && /^\d{4}-\d{2}-\d{2}$/.test(d) ? d : null;
}

const user = await session;
state.hasArea = Boolean(user?.location);
state.aiNotes = user?.ai_summary_opt_in === true;
accountZone = user?.timezone || null;
offerDeviceZone(user, (zone) => {
  accountZone = zone;
  load(requestedDate() || LATEST);
});
const tagData = await api.get("/tags").catch((e) => { showError(e.message); return { tags: [], categories: [] }; });
state.tags = tagData.tags;
state.categories = tagData.categories;

$("day-prev").addEventListener("click", () => go(addDays(state.date, -1)));
$("day-next").addEventListener("click", () => go(addDays(state.date, 1)));
$("day-input").addEventListener("change", (e) => { if (e.target.value) go(e.target.value); });
$("day-today").addEventListener("click", (e) => { e.preventDefault(); go(state.today); });
window.addEventListener("popstate", () => load(requestedDate() || state.today));

// Without a date in the address, "today" comes from the server (the user's own time zone).
await load(requestedDate() || LATEST);

// Arriving from the dashboard with #slot-morning (etc.): the cards are drawn by script, so the browser
// couldn't jump there itself. Scroll to that check-in and put the keyboard on its header button, not on a face:
// a focused face looks picked, and an arrow key or space would really pick it.
const target = arrivedFor && document.getElementById(`slot-${arrivedFor}`);
arrivedFor = null;  // used up: changing the day later opens by the clock
if (target) {
  target.scrollIntoView({ block: "start" });
  target.querySelector(".slot__toggle")?.focus({ preventScroll: true });
}

// Follow the clock: when morning turns to afternoon (and so on) while the page is open, open the new part of
// the day and fold the rest, unless the user is in the middle of filling one in.
setInterval(() => {
  if (currentSlot() === state.shownSlot) return;
  const busy = SLOTS.some((s) => state.drafts[s.key] && (state.drafts[s.key].mood || state.drafts[s.key].note)
    || state.editing[s.key]);
  if (busy) return;
  state.open = {};
  // At 4am last night's page gives way to the new day (only when no date was asked for).
  if (!requestedDate() && state.date !== activeDay()) { load(LATEST); return; }
  render();
}, 60 * 1000);
