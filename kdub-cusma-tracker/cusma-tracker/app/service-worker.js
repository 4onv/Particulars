/* The Pages build prepends RELEASE, CORE and DEMO for the synthetic workspace. */
const scope = new URL(self.registration.scope);
const prefix = "particulars:" + scope.pathname + ":";
const cacheName = prefix + RELEASE;
const savedDemo = new URL(".offline-complete", scope).href;
const oldPack = new URL(".offline-previous", scope).href;
let saving;
let retryAfter = 0;

function previousCaches(names) {
  return names.filter(name => name.startsWith(prefix) && name !== cacheName);
}

async function addPages(cache, paths) {
  for (let i = 0; i < paths.length; i += 6) {
    await Promise.all(paths.slice(i, i + 6).map(async path => {
      const url = new URL(path, scope).href;
      if (!(await cache.match(url))) await cache.add(new Request(url, {cache: "reload"}));
    }));
  }
}

function saveDemo(cache) {
  if (!saving) saving = (async () => {
    await addPages(cache, DEMO);
    await cache.put(savedDemo, new Response(RELEASE));
    const backup = await cache.match(oldPack);
    if (backup) {
      await caches.delete(await backup.text());
      await cache.delete(oldPack);
    }
  })().finally(() => { saving = null; });
  return saving;
}

async function resumeSavedPack() {
  if (Date.now() < retryAfter) return;
  const cache = await caches.open(cacheName);
  if (!(await cache.match(oldPack))) return;
  try {
    await saveDemo(cache);
  } catch {
    // Keep the complete previous pack available if the connection drops mid-upgrade.
    retryAfter = Date.now() + 30_000;
  }
}

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await addPages(cache, CORE);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const old = previousCaches(await caches.keys());
    let legacyShell = false;
    let backup;
    for (const name of old) {
      const previous = await caches.open(name);
      const home = await previous.match(scope.href);
      legacyShell = !!home && !(await home.text()).includes("data-workspace-asset");
      const keys = new Set((await previous.keys()).map(request => request.url));
      // Complete packs from before the marker include these three alternate outcomes.
      const hadSavedDemo = ["approved", "rejected", "confirmation"].every(state =>
        keys.has(new URL("review/" + state + "/supplier/verified/downloads/particulars-dossier.json", scope).href));
      if (keys.has(savedDemo) || (legacyShell && hadSavedDemo)) backup = name;
    }
    if (backup) await (await caches.open(cacheName)).put(oldPack, new Response(backup));
    await Promise.all(old.filter(name => name !== backup).map(name => caches.delete(name)));
    await self.clients.claim();
    if (!legacyShell) return;
    // The original cache-first worker could leave dashboard and index tabs
    // without controls. Migrate those read-only screens in place. A reviewer
    // editing an invoice or a reply gets the update on their next navigation.
    const readOnly = /^(?:review\/(?:approved|rejected|confirmation)\/)?(?:supplier\/(?:received|verified)\/)?(?:flags(?:\/all)?\/|docs\/|export\/)?$/;
    for (const client of await self.clients.matchAll({type: "window"})) {
      const url = new URL(client.url);
      if (url.origin === scope.origin && url.pathname.startsWith(scope.pathname) &&
          readOnly.test(url.pathname.slice(scope.pathname.length))) {
        // Navigation dispatches fetch after activation completes.
        client.navigate(client.url).catch(() => {});
      }
    }
  })());
});

self.addEventListener("message", event => {
  if (event.data !== "save-demo" || !event.ports[0]) return;
  const port = event.ports[0];
  event.waitUntil((async () => {
    try {
      await saveDemo(await caches.open(cacheName));
      port.postMessage(true);
    } catch {
      port.postMessage(false);
    }
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return;
  const page = request.mode === "navigate" || url.pathname.endsWith("/");
  const download = url.pathname.includes("/downloads/");
  if (!page && !download && !url.pathname.includes("/static/")) return;
  if (page) event.waitUntil(resumeSavedPack());
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(request);
    if (cached && !page && !download) return cached;
    try {
      // Release HTML and dossier URLs stay stable across deployments. Always
      // revalidate them online. Only content-versioned assets are cache-first.
      const response = await fetch(request, page || download ? {cache: "no-cache"} : {});
      if (response.ok && (page || download)) {
        try { await cache.put(request, response.clone()); } catch { /* Storage can be full. */ }
      }
      if (cached && response.status >= 500) return cached;
      return response;
    } catch (error) {
      if (cached) return cached;
      const backup = await cache.match(oldPack);
      if (backup) {
        const saved = await caches.match(request, {cacheName: await backup.text()});
        if (saved) return saved;
      }
      if (request.mode !== "navigate") throw error;
      return Response.redirect(new URL("static/offline.html", scope).href);
    }
  })());
});
