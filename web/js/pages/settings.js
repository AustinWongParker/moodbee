// Settings page: your area (for weather), time zone, AI summary opt-in, animations, and account actions
// (sign out, sign out everywhere, export, delete).
import { api } from "../api.js";
import { session } from "../layout.js";
import { setAnimationsOff } from "../motion.js";
import { showDonation } from "../donate.js";

const errorBox = document.getElementById("settings-error");
const status = document.getElementById("status");

function fail(err) {
  errorBox.textContent = err.message;
  errorBox.scrollIntoView({ block: "center" });
}

function say(text) {
  status.textContent = text;
}

showDonation();

let user = await session;
if (user) document.getElementById("account-email").textContent = user.email;

async function saveMe(changes) {
  errorBox.textContent = "";
  const data = await api.patch("/me", changes);
  user = data.user;
  return user;
}

// --- Your area ----------------------------------------------------------------------------------

const areaCurrent = document.getElementById("area-current");
const areaForm = document.getElementById("area-form");
const areaQuery = document.getElementById("area-query");
const areaResults = document.getElementById("area-results");
const areaLocate = document.getElementById("area-locate");
const areaRemove = document.getElementById("area-remove");

function showArea() {
  const loc = user?.location;
  areaCurrent.textContent = "";
  if (loc) {
    areaCurrent.append("Weather is looked up for ");
    const strong = document.createElement("strong");
    strong.textContent = loc.place_name || `${loc.latitude}, ${loc.longitude}`;
    areaCurrent.append(strong, ".");
  } else {
    areaCurrent.textContent = "No area set, so Insights won't show weather.";
  }
  areaRemove.hidden = !loc;
}

async function setArea(location, label) {
  const had = user?.location;
  await saveMe({ location });
  // The cached weather belonged to the old area: forget it so the new area's weather loads.
  if (had) await api.post("/insights/weather/reset").catch(() => {});
  closeResults();
  showArea();
  say(label);
}

// Places are suggested as you type: after a short pause (300 ms), from 2 letters on. Each answer is kept for the
// visit, so going back over the same letters asks again for nothing, and an answer to older letters is dropped.
// Search (or Enter) asks straight away. The search allows 30 a minute and 300 a day per account; after a
// "too many" answer, typing stops asking for a minute.
const SUGGEST_DELAY = 300;
const MIN_LETTERS = 2;
const placeCache = new Map();
let suggestTimer = null;
let latestAsk = 0;
let pausedUntil = 0;

function placeButtons() {
  return [...areaResults.querySelectorAll(".settings-place")];
}

function closeResults() {
  areaResults.hidden = true;
  areaResults.textContent = "";
  areaQuery.setAttribute("aria-expanded", "false");
}

function showPlaces(places) {
  areaResults.textContent = "";
  if (!places.length) {
    const li = document.createElement("li");
    li.className = "settings-places__empty";
    li.textContent = "No places found. Try a nearby larger town.";
    areaResults.append(li);
  }
  for (const place of places) {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.className = "settings-place";
    b.textContent = place.name;
    b.addEventListener("click", () =>
      // Sent back exactly as the search gave it, with its signature: the server only saves a name it handed out.
      setArea({ latitude: place.latitude, longitude: place.longitude, place_name: place.name,
        region: place.region, country_code: place.country_code, country_name: place.country_name,
        signature: place.signature },
        `Area set to ${place.name}.`).then(() => { areaQuery.value = ""; }).catch(fail));
    li.append(b);
    areaResults.append(li);
  }
  areaResults.hidden = false;
  areaQuery.setAttribute("aria-expanded", "true");
  say(places.length ? `${places.length} places found. Press the down arrow to choose one.` : "No places found.");
}

async function searchPlaces(q, { typing = false } = {}) {
  const key = q.toLowerCase();
  const ask = ++latestAsk;
  if (placeCache.has(key)) {
    showPlaces(placeCache.get(key));
    return;
  }
  if (typing && Date.now() < pausedUntil) return;
  const button = document.getElementById("area-search");
  button.setAttribute("aria-busy", "true");
  try {
    const { places } = await api.get(`/insights/places?q=${encodeURIComponent(q)}`);
    placeCache.set(key, places);
    if (ask === latestAsk) showPlaces(places);  // newer letters were typed meanwhile: their answer wins
  } catch (err) {
    if (err.status === 429) {
      pausedUntil = Date.now() + 60_000;
      if (typing) {
        say("Lots of searches just now. Wait a minute, or press Search.");
        return;
      }
    }
    if (ask === latestAsk) fail(err);
  } finally {
    if (ask === latestAsk) button.removeAttribute("aria-busy");
  }
}

areaQuery.setAttribute("aria-controls", "area-results");
areaQuery.setAttribute("aria-expanded", "false");

areaQuery.addEventListener("input", () => {
  clearTimeout(suggestTimer);
  areaQuery.removeAttribute("aria-invalid");
  const q = areaQuery.value.trim();
  if (q.length < MIN_LETTERS) {
    latestAsk++;  // any answer still on its way is for letters that are gone
    closeResults();
    return;
  }
  suggestTimer = setTimeout(() => searchPlaces(q, { typing: true }), SUGGEST_DELAY);
});

// Down arrow from the box goes to the first place; up and down move between places; Escape goes back to the box.
areaQuery.addEventListener("keydown", (event) => {
  if (event.key === "ArrowDown" && !areaResults.hidden) {
    const first = placeButtons()[0];
    if (first) {
      event.preventDefault();
      first.focus();
    }
  } else if (event.key === "Escape" && !areaResults.hidden) {
    event.preventDefault();
    closeResults();
  }
});

areaResults.addEventListener("keydown", (event) => {
  const buttons = placeButtons();
  const at = buttons.indexOf(document.activeElement);
  if (at < 0) return;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const next = at + (event.key === "ArrowDown" ? 1 : -1);
    if (next < 0) areaQuery.focus();
    else buttons[Math.min(next, buttons.length - 1)].focus();
  } else if (event.key === "Escape") {
    event.preventDefault();
    closeResults();
    areaQuery.focus();
  }
});

areaForm.addEventListener("submit", (event) => {
  event.preventDefault();
  clearTimeout(suggestTimer);
  const q = areaQuery.value.trim();
  if (q.length < MIN_LETTERS) {
    areaQuery.setAttribute("aria-invalid", "true");
    say("Type at least 2 letters.");
    return;
  }
  areaQuery.removeAttribute("aria-invalid");
  searchPlaces(q);
});

if (!("geolocation" in navigator)) areaLocate.hidden = true;
areaLocate.addEventListener("click", () => {
  areaLocate.setAttribute("aria-busy", "true");
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      // Round here too (the server rounds again): about 1 km, never the exact spot.
      const latitude = Math.round(pos.coords.latitude * 100) / 100;
      const longitude = Math.round(pos.coords.longitude * 100) / 100;
      try {
        await setArea({ latitude, longitude },  // saved without a name: only the rounded coordinates
          "Area set from your location.");
      } catch (err) {
        fail(err);
      } finally {
        areaLocate.removeAttribute("aria-busy");
      }
    },
    (err) => {
      areaLocate.removeAttribute("aria-busy");
      fail(new Error(err.code === 1
        ? "Location permission was declined. You can search for your town instead."
        : "Couldn't find your location. You can search for your town instead."));
    },
    { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 },
  );
});

areaRemove.addEventListener("click", async () => {
  try {
    await saveMe({ location: null });
    await api.post("/insights/weather/reset").catch(() => {});
    showArea();
    say("Area removed. Saved weather was deleted.");
    areaLocate.focus();
  } catch (err) {
    fail(err);
  }
});

// --- Time zone ----------------------------------------------------------------------------------

const tzSelect = document.getElementById("tz-select");
const deviceTz = Intl.DateTimeFormat().resolvedOptions().timeZone;
const zones = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
const zoneList = Array.from(new Set(["UTC", ...zones, user?.timezone, deviceTz].filter(Boolean))).sort();
for (const zone of zoneList) {
  const option = document.createElement("option");
  option.value = zone;
  option.textContent = zone.replaceAll("_", " ");
  tzSelect.append(option);
}
tzSelect.value = user?.timezone || "UTC";
const tzDevice = document.getElementById("tz-device");
if (deviceTz && deviceTz !== tzSelect.value) {
  tzDevice.textContent = `This device is set to ${deviceTz.replaceAll("_", " ")}. `;
  const use = document.createElement("button");
  use.type = "button";
  use.className = "link-button";
  use.textContent = "Use that";
  use.addEventListener("click", () => {
    tzSelect.value = deviceTz;
    tzSelect.dispatchEvent(new Event("change"));
  });
  tzDevice.append(use);
}
tzSelect.addEventListener("change", async () => {
  try {
    await saveMe({ timezone: tzSelect.value });
    tzDevice.textContent = "";
    say(`Time zone set to ${tzSelect.value}.`);
  } catch (err) {
    tzSelect.value = user.timezone;
    fail(err);
  }
});

// --- AI summary ---------------------------------------------------------------------------------

const aiToggle = document.getElementById("ai-toggle");
const aiState = document.getElementById("ai-state");
aiToggle.checked = !!user?.ai_summary_opt_in;

function showAiState(configured) {
  if (aiToggle.checked) {
    aiState.textContent = configured === false
      ? "On. AI summaries aren't set up on this site yet, so nothing will be sent for now."
      : "On. Notes are sent only when you press the summary button on Insights.";
  } else {
    aiState.textContent = "Off. Your notes stay on moodbee.";
  }
}

let configured;
api.get("/insights/summary").then((s) => { configured = s.configured; showAiState(configured); }).catch(() => {});
showAiState();

aiToggle.addEventListener("change", async () => {
  try {
    await saveMe({ ai_summary_opt_in: aiToggle.checked });
    showAiState(configured);
    say(aiToggle.checked ? "AI summaries turned on." : "AI summaries turned off.");
  } catch (err) {
    aiToggle.checked = !aiToggle.checked;
    fail(err);
  }
});

// --- Animations ---------------------------------------------------------------------------------

const motionToggle = document.getElementById("motion-toggle");
const motionState = document.getElementById("motion-state");
const deviceReduces = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
function showMotionState() {
  motionState.textContent = motionToggle.checked
    ? (deviceReduces ? "On here, but this device asks for less motion, so moodbee stays still on it anyway."
      : "On. The bee flies and check-ins glow.")
    : "Off. Nothing on moodbee moves, on any of your devices.";
}
motionToggle.checked = !user?.animations_off;
showMotionState();
motionToggle.addEventListener("change", async () => {
  const off = !motionToggle.checked;
  try {
    await saveMe({ animations_off: off });
    setAnimationsOff(off);
    showMotionState();
    say(off ? "Animations turned off." : "Animations turned on.");
  } catch (err) {
    motionToggle.checked = !motionToggle.checked;
    fail(err);
  }
});

showArea();

// --- Account ------------------------------------------------------------------------------------

document.getElementById("signout").addEventListener("click", async () => {
  try {
    await api.post("/auth/signout");
    location.assign("/");
  } catch (err) {
    fail(err);
  }
});

document.getElementById("signout-everywhere").addEventListener("click", async () => {
  try {
    await api.post("/auth/signout-everywhere");
    location.assign("/signin");
  } catch (err) {
    fail(err);
  }
});

const confirmBox = document.getElementById("delete-confirm");
const word = document.getElementById("delete-word");

document.getElementById("delete-start").addEventListener("click", () => {
  confirmBox.hidden = false;
  word.value = "";
  word.focus();
});

document.getElementById("delete-cancel").addEventListener("click", () => {
  confirmBox.hidden = true;
  document.getElementById("delete-start").focus();
});

document.getElementById("delete-yes").addEventListener("click", async () => {
  if (word.value.trim() !== "DELETE") {
    word.setAttribute("aria-invalid", "true");
    status.textContent = "Type DELETE to confirm.";
    word.focus();
    return;
  }
  try {
    await api.delete("/me", { confirm: true });
    location.assign("/");
  } catch (err) {
    fail(err);
  }
});
