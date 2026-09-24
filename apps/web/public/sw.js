/* Nazariya service worker — offline reading + Web Push.
 *
 * Strategies:
 *   pages (navigations)   network-first (4 s timeout) → cached copy → /offline
 *   API GETs              stale-while-revalidate (reviewed content only; max 300 entries)
 *   map tiles (.mvt)      cache-first (max 3000 entries) — the area you browsed works offline
 *   /_next/static, icons  cache-first (immutable, hashed filenames)
 * Registered as /sw.js?api=<API origin> so it knows which cross-origin requests are ours.
 */
const VERSION = "v1";
const SHELL = `nz-shell-${VERSION}`;
const PAGES = `nz-pages-${VERSION}`;
const API = `nz-api-${VERSION}`;
const TILES = `nz-tiles-${VERSION}`;
const STATIC = `nz-static-${VERSION}`;
const KEEP = [SHELL, PAGES, API, TILES, STATIC];
const API_ORIGIN = new URL(self.location.href).searchParams.get("api") || "";

const SHELL_URLS = ["/", "/offline", "/up", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL)
      .then((c) => Promise.allSettled(SHELL_URLS.map((u) => c.add(new Request(u, { cache: "reload" })))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith("nz-") && !KEEP.includes(k)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("message", (event) => {
  if (event.data === "SKIP_WAITING") self.skipWaiting();
});

async function trim(cacheName, max) {
  const cache = await caches.open(cacheName);
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - max; i++) await cache.delete(keys[i]);
}

function timeout(ms) {
  return new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), ms));
}

async function networkFirstPage(request) {
  const cache = await caches.open(PAGES);
  try {
    const response = await Promise.race([fetch(request), timeout(4000)]);
    if (response.ok) {
      cache.put(request, response.clone());
      trim(PAGES, 80);
    }
    return response;
  } catch {
    return (
      (await cache.match(request)) ||
      (await caches.match(request, { cacheName: SHELL })) ||
      (await caches.match("/offline", { cacheName: SHELL })) ||
      new Response("Offline", { status: 503, headers: { "Content-Type": "text/plain" } })
    );
  }
}

async function staleWhileRevalidate(request, cacheName, max) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  const network = fetch(request)
    .then((response) => {
      if (response.ok) {
        cache.put(request, response.clone());
        trim(cacheName, max);
      }
      return response;
    })
    .catch(() => cached);
  return cached || network;
}

async function cacheFirst(request, cacheName, max) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (response.ok || response.status === 204) {
    cache.put(request, response.clone());
    if (max) trim(cacheName, max);
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  if (request.mode === "navigate") {
    event.respondWith(networkFirstPage(request));
    return;
  }
  if (url.pathname.endsWith(".mvt") || url.pathname.endsWith(".pbf")) {
    event.respondWith(cacheFirst(request, TILES, 3000));
    return;
  }
  if (API_ORIGIN && url.origin === API_ORIGIN && url.pathname.startsWith("/v1/public/")) {
    if (url.pathname.includes("/geo/locate") || url.pathname.includes("/push/")) return; // never cache
    event.respondWith(staleWhileRevalidate(request, API, 300));
    return;
  }
  if (url.origin === self.location.origin && (url.pathname.startsWith("/_next/static/") || /\.(png|svg|woff2?)$/.test(url.pathname))) {
    event.respondWith(cacheFirst(request, STATIC, 400));
  }
});

// ------------------------------------------------------------------ push

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "Nazariya", body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "Nazariya", {
      body: data.body || "",
      icon: "/icon-192.png",
      badge: "/icon-192.png",
      tag: data.tag,
      data: { url: data.url || "/" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/", self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      for (const w of wins) {
        if (w.url === target && "focus" in w) return w.focus();
      }
      return self.clients.openWindow(target);
    }),
  );
});
