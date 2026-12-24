// Today and Home: when the device is on another time zone than the account (a trip, a new phone), offer a one-tap
// switch. The account's zone decides "today" on the server and the part of the day on the pages, so the two always
// agree; this only keeps the account's zone up to date with where the user is.
//
// It asks instead of switching by itself, because the zone may have been picked by hand in Settings on purpose.
// "Keep" is remembered on this device for that pair of zones, so it asks again only when the device moves again.
import { api } from "./api.js";
import { deviceTimeZone } from "./slots.js";

const pretty = (zone) => zone.replaceAll("_", " ");
const keptKey = (account, device) => `moodbee:tz-kept:${account}|${device}`;

function remembered(key) {
  try { return localStorage.getItem(key) === "1"; } catch { return false; }
}

function remember(key) {
  try { localStorage.setItem(key, "1"); } catch { /* private mode: it will ask again next time */ }
}

// Shows the prompt at the top of <main> if it applies. onSwitched runs after the account's zone was changed.
export function offerDeviceZone(user, onSwitched = () => location.reload()) {
  const device = deviceTimeZone();
  const account = user?.timezone;
  if (!user || !device || !account || device === account || remembered(keptKey(account, device))) return;
  // Two names for the same clock (Asia/Calcutta and Asia/Kolkata, say) don't need a question.
  try {
    const now = new Date();
    const at = (timeZone) => now.toLocaleString("en-GB", { timeZone });
    if (at(device) === at(account) && new Intl.DateTimeFormat("en-GB", { timeZone: device, timeZoneName: "long" })
      .format(now) === new Intl.DateTimeFormat("en-GB", { timeZone: account, timeZoneName: "long" }).format(now)) return;
  } catch {
    /* a zone this browser doesn't know: ask */
  }

  const box = document.createElement("div");
  box.className = "alert alert--info tz-prompt";
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", "Time zone");
  const text = document.createElement("p");
  text.className = "tz-prompt__text";
  text.textContent = `Your device is on ${pretty(device)} time, and your account uses ${pretty(account)}. `
    + "Your days and check-ins follow the account's time zone.";
  const actions = document.createElement("p");
  actions.className = "tz-prompt__actions";
  const use = document.createElement("button");
  use.type = "button";
  use.className = "btn btn--honey btn--small";
  use.textContent = `Switch to ${pretty(device)}`;
  const keep = document.createElement("button");
  keep.type = "button";
  keep.className = "btn btn--ghost btn--small";
  keep.textContent = `Keep ${pretty(account)}`;
  const status = document.createElement("span");
  status.className = "tz-prompt__status";
  status.setAttribute("role", "status");
  actions.append(use, " ", keep, " ", status);
  box.append(text, actions);

  use.addEventListener("click", async () => {
    use.setAttribute("aria-busy", "true");
    try {
      await api.patch("/me", { timezone: device });
      box.remove();
      onSwitched(device);
    } catch (err) {
      status.textContent = err.message || "Couldn't change the time zone. Try again in Settings.";
    } finally {
      use.removeAttribute("aria-busy");
    }
  });
  keep.addEventListener("click", () => {
    remember(keptKey(account, device));
    box.remove();
  });

  const main = document.getElementById("main");
  main?.prepend(box);
}
