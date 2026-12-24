// Whether to animate anything: off when the user turned animations off in Settings (saved on their account,
// remembered on this device so pages start still without waiting for the server), or when their device
// asks for reduced motion.
//
// js/layout.js applies it: <html class="no-motion"> stops every CSS animation and transition (css/base.css).
// Scripts that animate (the flying bee, map zooms) check motionOff() and listen for "moodbee:motion".

const KEY = "moodbee:animations-off";
const reduceQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

function remembered() {
  try { return localStorage.getItem(KEY) === "1"; } catch { return false; }
}

export function motionOff() {
  return reduceQuery.matches || document.documentElement.classList.contains("no-motion");
}

// Apply the user's choice (true = animations off) on this page and remember it on this device.
export function setAnimationsOff(off) {
  try { localStorage.setItem(KEY, off ? "1" : "0"); } catch { /* private mode: this page only */ }
  const changed = document.documentElement.classList.contains("no-motion") !== off;
  document.documentElement.classList.toggle("no-motion", off);
  if (changed) window.dispatchEvent(new CustomEvent("moodbee:motion", { detail: { off: motionOff() } }));
}

// At once, before the server answers: what this device remembers.
document.documentElement.classList.toggle("no-motion", remembered());
reduceQuery.addEventListener?.("change", () =>
  window.dispatchEvent(new CustomEvent("moodbee:motion", { detail: { off: motionOff() } })));
