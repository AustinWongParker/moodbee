// moodbee service worker, served at /sw.js by app/pwa.py, which fills in VERSION and SHELL.
//
// What it keeps on the phone: only the app shell (the offline page, CSS, JS and images), in a cache named
// after VERSION. A deploy changes VERSION, so the new worker fills a new cache and deletes the old ones.
// What it never keeps: /api/ responses and pages, which can hold personal data. Those always go to the server.
// Offline, a page you open shows the offline page instead.

const VERSION = "__MOODBEE_VERSION__";
const SHELL = ["__MOODBEE_SHELL__"];
// true on UAT and local testing (see app/pwa.py): always ask the server first, use the copy only offline.
const NETWORK_FIRST = "__MOODBEE_NETWORK_FIRST__";
const PREFIX = "moodbee-shell-";
const CACHE = PREFIX + VERSION;
const OFFLINE_PAGE = "/offline";

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    // "reload" skips the browser's HTTP cache, so the new cache never starts with old files.
    await cache.addAll(SHELL.map((url) => new Request(url, { cache: "reload", credentials: "same-origin" })));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith(PREFIX) && name !== CACHE) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // never cached, never touched

  if (request.mode === "navigate") {
    event.respondWith(fetch(request).catch(async () => {
      const offline = await caches.match(OFFLINE_PAGE, { cacheName: CACHE });
      return offline || new Response("You're offline. Your moods are safe on the server.",
        { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } });
    }));
    return;
  }

  if (SHELL.includes(url.pathname) && url.pathname !== OFFLINE_PAGE) {
    event.respondWith((async () => {
      if (NETWORK_FIRST) {
        try {
          return await fetch(request, { cache: "no-store" });
        } catch {
          return (await caches.match(url.pathname, { cacheName: CACHE })) || Response.error();
        }
      }
      const cached = await caches.match(url.pathname, { cacheName: CACHE });
      return cached || fetch(request);
    })());
  }
});
