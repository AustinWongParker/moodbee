// Shared layout: fills <header id="site-header"> and <footer id="site-footer"> on every page,
// and finds out who is signed in. Pages don't edit this file; they import from it:
//
//   import { session } from "/js/layout.js";
//   const user = await session;   // the signed-in user, or null on public pages
//
// <body data-page="today"> marks the current nav item. Pages without data-auth="public" need sign-in:
// the server redirects visitors, and this file does too if the session ends while the page is open.

import { api, ApiError } from "./api.js";
import "./pwa.js"; // service worker and the "add to home screen" hint
import { setAnimationsOff } from "./motion.js"; // the user's "animations off" choice (Settings)

const NAV = [
  { page: "dashboard", href: "/dashboard", label: "Home",
    icon: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>' },
  { page: "today", href: "/today", label: "Today",
    icon: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>' },
  { page: "calendar", href: "/calendar", label: "Calendar",
    icon: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>' },
  { page: "insights", href: "/insights", label: "Insights",
    icon: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>' },
  { page: "community", href: "/community", label: "Community", short: "People",
    icon: '<circle cx="9" cy="8" r="3"/><circle cx="17" cy="9" r="2.5"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M15 14.5c3 0 6 2 6 5.5"/>' },
  { page: "buzzing", href: "/buzzing", label: "Buzzing",
    icon: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9S14.5 18.3 12 21M12 3C9.5 5.7 8.2 8.7 8.2 12s1.3 6.3 3.8 9"/>' },
  { page: "settings", href: "/settings", label: "Settings",
    icon: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>' },
];

const body = document.body;
const isPublic = body.dataset.auth === "public";
const currentPage = body.dataset.page;

function icon(paths) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
}

function renderHeader(user, pending = false) {
  const header = document.getElementById("site-header");
  if (!header) return;
  const home = user ? "/dashboard" : "/";
  const logout = '<button class="btn btn--small btn--ghost" type="button" data-logout>Log out</button>';
  let actions = "";
  if (pending) {
    actions = "";
  } else if (!user && currentPage !== "signin") {
    actions = '<a class="btn btn--small btn--ghost" href="/signin">Sign in</a>' +
      '<a class="btn btn--small btn--honey" href="/signin?new=1"><span class="site-header__long">Create account</span>' +
      '<span class="site-header__short">Sign up</span></a>';  // phones show the short label (css/base.css)
  } else if (user && isPublic) {
    actions = '<a class="btn btn--small" href="/dashboard">Open moodbee</a>' + logout;
  } else if (user) {
    actions = logout;
  }
  header.innerHTML = `
    <div class="site-header__inner">
      <a class="site-header__logo" href="${home}">
        <img src="/img/moodbee-wordmark.png" alt="moodbee" width="240" height="44">
      </a>
      ${user && !isPublic ? '<nav class="app-nav" aria-label="Main"><ul></ul></nav>' : ""}
      <div class="site-header__actions">${actions}</div>
    </div>`;

  header.querySelector("[data-logout]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await api.post("/auth/signout");
      location.assign("/");
    } catch (err) {
      console.error(err);
      button.disabled = false;
      alert("Couldn't log out. Check your connection and try again.");
    }
  });

  const list = header.querySelector(".app-nav ul");
  if (list) {
    for (const item of NAV) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = item.href;
      a.title = item.label;
      a.innerHTML = item.short
        ? `${icon(item.icon)}<span class="app-nav__long">${item.label}</span><span class="app-nav__short" aria-hidden="true">${item.short}</span>`
        : `${icon(item.icon)}<span>${item.label}</span>`;
      if (item.page === currentPage) a.setAttribute("aria-current", "page");
      li.append(a);
      list.append(li);
    }
    body.classList.add("has-tabbar");
  }
}

function renderFooter() {
  const footer = document.getElementById("site-footer");
  if (!footer) return;
  footer.innerHTML = `
    <div class="site-footer__inner">
      <span>moodbee</span>
      <a href="/about">About</a>
      <a href="/about#credits">Credits and data sources</a>
      <a href="/privacy">Privacy</a>
      <a href="/privacy#health-data">Consumer health data</a>
      <a href="/terms">Terms</a>
      <span class="site-footer__credit">Bee artwork by Adrian Ortiz</span>
    </div>`;
}

async function loadSession() {
  try {
    const { user } = await api.get("/auth/session");
    if (!user && !isPublic) {
      location.replace(`/signin?next=${encodeURIComponent(location.pathname)}`);
      return new Promise(() => {}); // never resolves: we're leaving the page
    }
    return user;
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      if (!isPublic) {
        location.replace(`/signin?next=${encodeURIComponent(location.pathname)}`);
        return new Promise(() => {}); // never resolves: we're leaving the page
      }
      return null;
    }
    console.error(err);
    return null;
  }
}

export const session = loadSession();

// Draw at once (app pages: the server already checked sign-in), then again when we know the user.
renderHeader(isPublic ? null : {}, true);
renderFooter();
session.then((user) => {
  renderHeader(user);
  if (user) setAnimationsOff(user.animations_off === true);  // the account's choice wins over this device's memory
});
