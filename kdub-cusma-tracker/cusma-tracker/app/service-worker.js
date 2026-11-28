/* The Pages build prepends RELEASE, CORE and DEMO for the public shell and examples. */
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
  if (event.data?.type === "device-workspace-capability") {
    event.ports[0]?.postMessage({version: 1});
    return;
  }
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

function readDeviceFile(slot, key) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("particulars-device:" + scope.pathname, 1);
    open.onupgradeneeded = () => {
      for (const store of ["files", "meta"]) {
        if (!open.result.objectStoreNames.contains(store)) open.result.createObjectStore(store);
      }
    };
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      const tx = db.transaction("files");
      const get = tx.objectStore("files").get([slot, key]);
      tx.oncomplete = () => { db.close(); resolve(get.result); };
      tx.onabort = tx.onerror = () => { db.close(); reject(tx.error); };
    };
  });
}

const staticURL = new URL("static/", scope).href;
const readerAssets = new Map(CORE.filter(path => /^static\/[\w-]+\.(?:css|js)(?:\?|$)/.test(path)).map(path => {
  const url = new URL(path, scope);
  return [url.pathname, url.pathname + url.search];
}));

function currentDevicePage(html) {
  // The importer supplies the head up to <title>. The title and sanitized
  // body belong to the workspace and must round-trip byte for byte.
  const title = html.indexOf("<title>");
  if (title < 0 || title > html.indexOf("</head><body>")) return html;
  const seen = new Set();
  const before = {
    "fr.js": "review-tools.css",
    "preferences.js": "es.js",
    "sample.js": "flag-review.js",
    "navigation.js": "review-tools.js",
  };
  const head = html.slice(0, title).replace(/<(?:script|link)\b[^>]*>/g, tag => {
    const attr = /\b(?:src|href)="([^"]+)"/.exec(tag);
    if (!attr) return tag;
    // The importer writes scope-absolute paths for its own static assets.
    const pathname = attr[1].split("?")[0];
    const current = readerAssets.get(pathname);
    if (!current) return tag;
    const file = pathname.slice(pathname.lastIndexOf("/") + 1);
    seen.add(file);
    const refreshed = tag.replace(attr[1], () => current);
    const extra = before[file];
    if (!extra || seen.has(extra)) return refreshed;
    const source = readerAssets.get(new URL("static/" + extra, scope).pathname);
    if (!source) return refreshed;
    return (extra.endsWith(".css")
      ? '<link data-workspace-asset rel="stylesheet" href="' + source + '">'
      : '<script data-workspace-asset defer src="' + source + '"></script>') + refreshed;
  });
  return head + html.slice(title);
}

const trustedScripts = CORE.filter(path => /^static\/[a-z0-9-]+\.js(?:\?|$)/i.test(path))
  .map(path => new URL(path.split("?")[0], scope).href);
const deviceCsp = [
  "default-src 'none'", "script-src " + trustedScripts.join(" "), "script-src-attr 'none'",
  // Server-rendered numeric chart bars use inline style attributes; no pack stylesheet is trusted.
  "style-src " + staticURL, "style-src-attr 'unsafe-inline'",
  "img-src " + staticURL, "font-src " + staticURL, "manifest-src " + staticURL,
  "connect-src " + new URL("device-workspace/", scope).href,
  "worker-src " + new URL("service-worker.js", scope).href,
  "object-src 'none'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'"
].join("; ");

async function devicePage(request, relative) {
  if (request.method !== "GET") return new Response(null, {status: 405});
  const match = relative.match(/^([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\/(.*)$/i);
  if (!match) return request.mode === "navigate" ? Response.redirect(scope.href) : new Response(null, {status: 404});
  let key;
  try { key = decodeURIComponent(match[2]); } catch { return new Response(null, {status: 400}); }
  if (key.startsWith("/") || /[\\\0]/.test(key) || key.split("/").some(part => part === "." || part === ".."))
    return new Response(null, {status: 400});
  if (!key || key.endsWith("/")) key += "index.html";
  const html = key.endsWith("/index.html") || key === "index.html";
  const format = key.match(/^downloads\/particulars-dossier\.(json|csv)$/)?.[1];
  if (!html && !format) return new Response(null, {status: 404});
  const body = await readDeviceFile(match[1], key).catch(() => null);
  if (typeof body !== "string") {
    return request.mode === "navigate" ? Response.redirect(scope.href) : new Response(null, {status: 404});
  }
  const headers = {
    "Content-Type": html ? "text/html; charset=utf-8" : format === "json" ? "application/json" : "text/csv; charset=utf-8",
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": deviceCsp,
  };
  if (format) headers["Content-Disposition"] = 'attachment; filename="particulars-dossier.' + format + '"';
  return new Response(html ? currentDevicePage(body) : body, {headers});
}

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return;
  const route = url.pathname.slice(scope.pathname.length);
  if (route.startsWith("device-workspace/")) {
    // Do not send document paths, source identifiers or workspace contents to the public host.
    event.respondWith(devicePage(request, route.slice("device-workspace/".length)));
    return;
  }
  if (request.method !== "GET") return;
  const page = request.mode === "navigate" || url.pathname.endsWith("/");
  // Review context changes the return link. All variants read the same document.
  const cacheKey = new URL(url);
  if (page) cacheKey.searchParams.delete("fromFlag");
  const download = url.pathname.includes("/downloads/");
  if (!page && !download && !url.pathname.includes("/static/")) return;
  if (page) event.waitUntil(resumeSavedPack());
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    const cached = await cache.match(cacheKey);
    if (cached && !page && !download) return cached;
    try {
      // Release HTML and dossier URLs stay stable across deployments. Always
      // revalidate them online. Only content-versioned assets are cache-first.
      const response = await fetch(request, page || download ? {cache: "no-cache"} : {});
      if (response.ok && (page || download)) {
        try { await cache.put(cacheKey, response.clone()); } catch { /* Storage can be full. */ }
      }
      if (cached && response.status >= 500) return cached;
      return response;
    } catch (error) {
      if (cached) return cached;
      const backup = await cache.match(oldPack);
      if (backup) {
        const saved = await caches.match(cacheKey, {cacheName: await backup.text()});
        if (saved) return saved;
      }
      if (request.mode !== "navigate") throw error;
      return Response.redirect(new URL("static/offline.html", scope).href);
    }
  })());
});
