/* The public site build supplies RELEASE and CORE. */
const scope = new URL(self.registration.scope);
const prefix = "particulars:" + scope.pathname + ":";
const cacheName = prefix + RELEASE;

self.addEventListener("install", event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(CORE)));
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) {
      if (name.startsWith(prefix) && name !== cacheName) await caches.delete(name);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== scope.origin ||
      !url.pathname.startsWith(scope.pathname)) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);
    if (cached) return cached;
    try {
      const response = await fetch(request);
      if (response.ok && (request.mode === "navigate" || url.pathname.endsWith(".json"))) {
        await cache.put(request, response.clone());
      }
      return response;
    } catch (error) {
      if (request.mode !== "navigate") throw error;
      return new Response('<!doctype html><html lang="en"><meta name="viewport" content="width=device-width"><title>Offline · Particulars</title><h1>This page needs a connection</h1><p><a href="' + scope.href + '">Return to the offline workspace</a></p></html>',
        {status: 503, headers: {"Content-Type": "text/html; charset=utf-8"}});
    }
  })());
});
