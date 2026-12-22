// Installable app: registers the service worker (web/sw.js) and shows a small, dismissible
// "Add moodbee to your home screen" hint. Loaded by js/layout.js on every page; pages don't import it.
//
// The hint uses the browser's own install prompt where there is one (Android, Chrome, Edge), and short
// Share → Add to Home Screen steps on iPhone/iPad Safari. It never shows inside the installed app, on the
// sign-in page, or again once dismissed or installed (remembered in localStorage on this device).

const DISMISSED_KEY = "mb_install_hint_dismissed";
const HIDE_ON = new Set(["signin", "offline"]);

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch((err) => console.warn("Service worker:", err));
  });
}

function isInstalled() {
  return navigator.standalone === true
    || ["standalone", "fullscreen", "minimal-ui"].some((mode) => matchMedia(`(display-mode: ${mode})`).matches);
}

function isIosSafari() {
  const ua = navigator.userAgent;
  const ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  return ios && /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS|OPiOS|GSA/.test(ua);
}

function dismissed() {
  try { return localStorage.getItem(DISMISSED_KEY) === "1"; } catch { return false; }
}

function remember() {
  try { localStorage.setItem(DISMISSED_KEY, "1"); } catch { /* private mode: hide for this page only */ }
}

const SHARE_ICON = '<svg class="install-hint__share" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-label="Share"><path d="M12 3v12M8 7l4-4 4 4"/><path d="M5 11v9h14v-9"/></svg>';
const CLOSE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';

let hint = null;

function hideHint() {
  hint?.remove();
  hint = null;
}

function showHint({ steps, onInstall }) {
  if (hint) return;
  const phone = matchMedia("(max-width: 47.99rem), (pointer: coarse)").matches;
  hint = document.createElement("aside");
  hint.className = "install-hint";
  hint.setAttribute("aria-label", "Install moodbee");
  hint.innerHTML = `
    <img class="install-hint__icon" src="/img/icons/icon-192.png" alt="" width="48" height="48">
    <div class="install-hint__text">
      <p class="install-hint__title">${phone ? "Add moodbee to your home screen" : "Install moodbee as an app"}</p>
      <p class="install-hint__steps"></p>
    </div>
    <div class="install-hint__actions"></div>
    <button type="button" class="install-hint__close" aria-label="Dismiss">${CLOSE_ICON}</button>`;

  const stepsEl = hint.querySelector(".install-hint__steps");
  if (steps) {
    stepsEl.innerHTML = `Tap ${SHARE_ICON} <strong>Share</strong>, then <strong>Add to Home Screen</strong>.`;
  } else {
    stepsEl.textContent = "One tap to today's check-ins, like an app.";
  }
  if (onInstall) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn--honey btn--small";
    button.textContent = phone ? "Add" : "Install";
    button.addEventListener("click", onInstall);
    hint.querySelector(".install-hint__actions").append(button);
  }
  hint.querySelector(".install-hint__close").addEventListener("click", () => {
    remember();
    hideHint();
  });
  document.body.append(hint);
}

function canHint() {
  return !isInstalled() && !dismissed() && !HIDE_ON.has(document.body.dataset.page);
}

// Android / Chrome / Edge: the browser says when it can install; we show our hint and use its prompt.
window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  if (!canHint()) return;
  showHint({
    onInstall: async () => {
      event.prompt();
      const { outcome } = await event.userChoice;
      if (outcome === "accepted") remember();
      hideHint();
    },
  });
});

window.addEventListener("appinstalled", () => {
  remember();
  hideHint();
});

// iPhone / iPad Safari has no install prompt: show the steps instead.
if (isIosSafari() && canHint()) {
  showHint({ steps: true });
}
