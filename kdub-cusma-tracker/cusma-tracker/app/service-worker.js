/* The Pages build prepends RELEASE, CORE and DEMO for the synthetic workspace. */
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

self.addEventListener("message", event => {
  if (event.data !== "save-demo" || !event.ports[0]) return;
  const result = event.ports[0];
  event.waitUntil((async () => {
    try {
      const cache = await caches.open(cacheName);
      for (let i = 0; i < DEMO.length; i += 5) {
        await Promise.all(DEMO.slice(i, i + 5).map(async url => {
          if (!(await cache.match(url))) await cache.add(url);
        }));
      }
      result.postMessage(true);
    } catch {
      result.postMessage(false);
    }
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return;
  const page = request.mode === "navigate" || url.pathname.endsWith("/");
  if (!page && !url.pathname.includes("/downloads/") && !url.pathname.includes("/static/")) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);
    if (cached) return cached;
    try {
      const response = await fetch(request);
      if (response.ok && (page || url.pathname.includes("/downloads/"))) {
        try { await cache.put(request, response.clone()); } catch { /* Storage can be full. */ }
      }
      return response;
    } catch (error) {
      if (request.mode !== "navigate") throw error;
      return new Response('<!doctype html><html lang="en"><meta name="viewport" content="width=device-width"><title>Offline · Particulars</title><body style="background:#181815;color:white;font:1.1rem system-ui;padding:8vw"><h1>This page needs a connection</h1><a style="color:#f3c750" href="' + scope.href + '">Return to the saved dashboard</a></body></html>',
        {status: 503, headers: {"Content-Type": "text/html; charset=utf-8"}});
    }
  })());
});
