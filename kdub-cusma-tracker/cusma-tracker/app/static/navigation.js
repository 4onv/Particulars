/* Keep one workspace painted across HTML pages. Every destination is also a regular URL. */
(() => {
  const scriptURL = new URL(document.currentScript.src);
  const site = new URL("../", scriptURL);
  const root = document.documentElement;
  const main = document.getElementById("main");
  const header = document.querySelector(".topbar");
  new ResizeObserver(() => {
    root.style.setProperty("--workspace-header-height", Math.ceil(header.getBoundingClientRect().height) + "px");
  }).observe(header);
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const pageKey = url => url.pathname + url.search;
  const pages = new Map();
  const currentAssets = sharedAssets(document, location.href);
  navigator.serviceWorker?.addEventListener("controllerchange", () => pages.clear());
  const positions = new Map();
  let rendered = pageKey(location);
  let visit = 0;
  let currentEntry = history.state?.particularsEntry || newEntry();
  let scrollFrame = 0;
  let activeSection = "";
  let materials;
  let sectionLinks = [];
  const vaultQueries = new Map();
  let refreshVault;

  function newEntry() {
    return Math.random().toString(36).slice(2);
  }

  function sharedAssets(doc, base) {
    return Array.from(doc.querySelectorAll("head [data-workspace-asset]"), element =>
      new URL(element.getAttribute("src") || element.getAttribute("href"), base).href
    ).join("\n");
  }

  function updateSection() {
    scrollFrame = 0;
    if (!materials) return;
    const top = materials.getBoundingClientRect().top;
    const nearEnd = scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    const readingMaterials = scrollY > 1 &&
      (top <= Math.min(160, innerHeight * .26) || (nearEnd && top < innerHeight));
    const section = readingMaterials ? "materials" : "overview";
    if (section === activeSection) return;
    activeSection = section;
    for (const link of sectionLinks) {
      const active = link.dataset.section === section;
      link.classList.toggle("selected", active);
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
  }

  function scheduledSection() {
    if (materials && !scrollFrame) scrollFrame = requestAnimationFrame(updateSection);
  }

  function bindVault() {
    refreshVault = null;
    // The column header also identifies vaults in older saved ZIP workspaces.
    const vault = main.querySelector(".index-head.doc-cols")?.closest(".panel");
    if (!vault) return;
    const rows = Array.from(vault.querySelectorAll("details.index-row"));
    if (!rows.length) return;
    vault.classList.add("document-vault");
    const hasReferences = rows.some(row => row.hasAttribute("data-document-refs"));
    const bar = document.createElement("div");
    bar.className = "vault-search";
    bar.dataset.verbatim = "";
    bar.innerHTML = `<div class="vault-search-field"><label class="search-box"><svg class="icon" aria-hidden="true"><use></use></svg>
      <input type="search" enterkeyhint="search" autocomplete="off" data-vault-search></label>
      <button type="button" class="ghost" hidden><span aria-hidden="true">×</span></button></div><span class="small" role="status"></span>`;
    bar.querySelector("use").setAttribute("href", new URL("static/vendor/tabler.svg#search", site));
    const input = bar.querySelector("input"), clear = bar.querySelector("button"), status = bar.querySelector("[role=status]");
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.dataset.verbatim = "";
    empty.hidden = true;
    vault.prepend(bar);
    vault.append(empty);
    const fold = value => value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const records = rows.map(row => {
      let refs = [];
      try {
        const values = JSON.parse(row.dataset.documentRefs || "[]");
        if (Array.isArray(values)) refs = values.filter(value => typeof value === "string");
      } catch { /* An older or externally prepared workspace may omit reference metadata. */ }
      const hit = document.createElement("small");
      hit.className = "vault-match";
      hit.dataset.verbatim = "";
      hit.hidden = true;
      row.querySelector(".record-name > span")?.append(hit);
      const name = row.querySelector(".record-name strong");
      if (name) {
        const segments = name.textContent.split(/([_/-]+)/);
        name.replaceChildren();
        segments.forEach((segment, i) => {
          name.append(segment);
          if (i % 2) name.append(document.createElement("wbr"));
        });
      }
      return {row, hit, refs, keys: refs.map(fold)};
    });
    let copy, paths;
    function localize() {
      const lang = document.documentElement.lang;
      const messages = {
        fr: {name: "Rechercher dans les documents", placeholder: "Nom, dossier ou référence", files: "Nom ou dossier", clear: "Effacer", empty: "Aucun document trouvé. Essayez un autre terme.", of: "sur", reference: "Référence", claims: "affirmations", claim: "affirmation"},
        es: {name: "Buscar en los documentos", placeholder: "Nombre, carpeta o referencia", files: "Nombre o carpeta", clear: "Borrar", empty: "No se encontraron documentos. Prueba con otro término.", of: "de", reference: "Referencia", claims: "afirmaciones", claim: "afirmación"},
        en: {name: "Search the document vault", placeholder: "File name, folder or reference", files: "File name or folder", clear: "Clear", empty: "No documents found. Try a different search.", of: "of", reference: "Reference", claims: "claims", claim: "claim"}
      };
      copy = messages[lang] || messages.en;
      input.setAttribute("aria-label", copy.name);
      input.placeholder = hasReferences ? copy.placeholder : copy.files;
      clear.setAttribute("aria-label", copy.clear);
      clear.title = copy.clear;
      empty.textContent = copy.empty;
      paths = records.map(({row}) => {
        const summary = row.querySelector("summary");
        const claims = summary.children[2];
        if (claims) claims.dataset.unit = Number(claims.textContent) === 1 ? copy.claim : copy.claims;
        return fold([summary.querySelector("strong")?.textContent, summary.querySelector("small")?.textContent,
          summary.children[1]?.textContent, row.querySelector(".document-meta p")?.textContent].join(" "));
      });
      apply();
    }
    function apply() {
      const terms = fold(input.value).split(" ").filter(Boolean);
      let visible = 0;
      records.forEach(({row, hit, refs, keys}, index) => {
        const unmatched = terms.filter(term => !paths[index].includes(term));
        row.hidden = !unmatched.every(term => keys.some(key => key.includes(term)));
        if (!row.hidden) visible++;
        const ref = !unmatched.length || row.hidden ? -1 : keys.findIndex(key => unmatched.some(term => key.includes(term)));
        hit.hidden = ref < 0;
        if (ref >= 0) hit.textContent = copy.reference + " · " + refs[ref];
      });
      clear.hidden = !input.value;
      status.textContent = terms.length ? [visible, copy.of, records.length].join(" ") : "";
      empty.hidden = visible !== 0;
    }
    // Returning through the vault link or browser Back restores this workspace's list.
    const vaultPath = location.pathname;
    input.value = vaultQueries.get(vaultPath) || "";
    input.addEventListener("input", () => {
      if (input.value) vaultQueries.set(vaultPath, input.value);
      else vaultQueries.delete(vaultPath);
      apply();
    });
    clear.addEventListener("click", () => {
      input.value = "";
      vaultQueries.delete(vaultPath);
      apply();
      input.focus();
    });
    refreshVault = localize;
    localize();
  }

  function bindPage() {
    bindVault();
    materials = main.querySelector("#materials");
    sectionLinks = materials ? document.querySelectorAll(".nav-link[data-section]") : [];
    activeSection = "";
    updateSection();
    const search = main.querySelector("[data-input-search]");
    const filter = main.querySelector("[data-status-filter]");
    if (!search || !filter) return;
    const rows = Array.from(materials.querySelectorAll(".material-row"));
    function applyFilter() {
      const query = search.value.trim().toLocaleLowerCase();
      let count = 0;
      for (const row of rows) {
        const label = row.querySelector("summary").textContent.toLocaleLowerCase();
        row.hidden = (filter.value !== "" && filter.value !== row.dataset.status) || !label.includes(query);
        if (!row.hidden) count++;
      }
      materials.querySelector("[data-no-matches]").hidden = count > 0 || !rows.length;
      const report = materials.querySelector("[data-filter-result]");
      const message = count + (count === 1 ? " input shown" : " inputs shown");
      window.ParticularsSetText(report, message);
      scheduledSection();
    }
    search.addEventListener("input", applyFilter);
    filter.addEventListener("change", applyFilter);
    materials.querySelector("[data-clear-filter]").addEventListener("click", () => {
      search.value = "";
      filter.value = "";
      applyFilter();
      search.focus();
    });
  }

  function anchorTarget(hash) {
    if (!hash) return null;
    let target;
    try { target = document.getElementById(decodeURIComponent(hash.slice(1))); }
    catch { return null; }
    if (target?.classList.contains("flag-search-miss")) {
      const search = target.closest("[data-flag-board]").querySelector("[data-flag-search]");
      search.value = "";
      search.dispatchEvent(new Event("input", {bubbles: true}));
    }
    return target;
  }

  function showPosition(url, position) {
    const target = anchorTarget(url.hash);
    if (target) {
      let detail = target.closest("details");
      while (detail) {
        detail.open = true;
        detail = detail.parentElement.closest("details");
      }
    }
    if (position) window.scrollTo(position.x, position.y);
    else if (target) target.scrollIntoView();
    else window.scrollTo(0, 0);
    if (target && !target.matches("a, button, input, select, textarea, summary, [tabindex]")) target.tabIndex = -1;
    (target || main).focus({preventScroll: true});
    updateSection();
  }

  function workspaceURL(link) {
    if (!link || link.hasAttribute("download") || link.hasAttribute("data-dossier-format") ||
        (link.target && link.target !== "_self") || link.relList.contains("external")) return null;
    // During a slow Back/Forward traversal the old links remain on screen.
    const url = new URL(link.getAttribute("href"), new URL(rendered, site.origin));
    if (url.origin !== site.origin || !url.pathname.startsWith(site.pathname)) return null;
    const path = url.pathname.slice(site.pathname.length);
    if (/^(static|api|downloads)(\/|$)/.test(path) || /\/downloads\//.test(path) ||
        path.startsWith("export/latest/") || /\.[^/]+$/.test(path)) return null;
    return url;
  }

  function readPage(url) {
    const source = new URL(url);
    source.searchParams.delete("fromFlag");
    const key = pageKey(source);
    if (pages.has(key)) return pages.get(key);
    const isSample = root.hasAttribute("data-sample-state");
    const page = fetch(key, {headers: {Accept: "text/html"}, cache: isSample ? "default" : "no-store"}).then(async response => {
      if (!response.ok || !response.headers.get("content-type")?.includes("text/html")) throw Error("Invalid workspace page");
      return {html: await response.text(), url: response.url || source.href};
    });
    // Public demo states have immutable meanings. A local reviewer always sees fresh evidence.
    if (isSample) {
      if (pages.size >= 8) pages.delete(pages.keys().next().value);
      pages.set(key, page);
      page.catch(() => { if (pages.get(key) === page) pages.delete(key); });
    }
    return page;
  }

  function rememberPosition() {
    const point = {x: scrollX, y: scrollY};
    positions.set(currentEntry, point);
    return point;
  }

  function pushEntry(url) {
    if (url.href === location.href) return;
    history.replaceState({...history.state, particularsEntry: currentEntry, particularsScroll: rememberPosition()}, "");
    currentEntry = newEntry();
    history.pushState({particularsEntry: currentEntry}, "", url);
  }

  async function navigate(url, traversal, form) {
    const id = ++visit;
    const differentPage = pageKey(url) !== rendered;
    try {
      if (differentPage || form) {
        main.setAttribute("aria-busy", "true");
        let response;
        if (form) {
          const saved = await fetch(url, {method: "POST", body: new FormData(form), headers: {Accept: "text/html"}});
          if (!saved.headers.get("content-type")?.includes("text/html")) throw Error("Unexpected form response");
          // Keep validation errors on the editable form's GET URL.
          response = {url: saved.redirected ? saved.url : location.href, html: await saved.text()};
        } else {
          response = await readPage(url);
        }
        if (id !== visit) return;
        const dest = new URL(response.url);
        if (!form) {
          dest.hash = url.hash;
          if (url.searchParams.has("fromFlag")) dest.searchParams.set("fromFlag", url.searchParams.get("fromFlag"));
        }
        url = dest;
        const next = new DOMParser().parseFromString(response.html, "text/html");
        const blocks = [".sidebar", ".breadcrumbs", ".mobile-menu nav", "#main", "footer"].map(selector =>
          [document.querySelector(selector), next.querySelector(selector)]);
        if (sharedAssets(next, dest) !== currentAssets ||
            blocks.some(([current, incoming]) => !current || !incoming)) throw Error("Different page layout");
        if (traversal) currentEntry = traversal.particularsEntry;
        else pushEntry(dest);
        root.classList.remove("workspace-arriving");
        document.querySelector(".mobile-brand").href = new URL(next.querySelector(".mobile-brand").getAttribute("href"), dest).href;
        header.querySelector(".mobile-menu").open = false;
        for (const [current, incoming] of blocks) {
          current.className = incoming.className;
          current.replaceChildren(...incoming.childNodes);
        }
        for (const name of ["view", "sampleState", "sampleClaim", "showIntro"]) {
          if (name in next.documentElement.dataset) root.dataset[name] = next.documentElement.dataset[name];
          else delete root.dataset[name];
        }
        document.title = next.title;
        rendered = pageKey(dest);
        bindPage();
        window.dispatchEvent(new CustomEvent("particulars:navigate"));
        if (!dest.hash && !traversal && !reducedMotion.matches) main.classList.add("route-arriving");
      } else if (traversal) {
        currentEntry = traversal.particularsEntry;
      } else {
        pushEntry(url);
      }
      const position = traversal && (positions.get(currentEntry) ?? traversal.particularsScroll);
      showPosition(url, position);
    } catch {
      if (id === visit) {
        if (form) {
          // A lost response can still mean the server committed the review. Never repeat the POST.
          const message = document.createElement("p");
          message.setAttribute("role", "alert");
          window.ParticularsSetText(message, "Couldn’t confirm whether your change was saved. Reload this page to check.");
          form.querySelector('[data-submit-error]')?.remove();
          message.dataset.submitError = "";
          form.append(message);
        } else if (traversal) location.replace(url);
        else location.assign(url);
      }
    } finally {
      if (id === visit) main.removeAttribute("aria-busy");
    }
  }

  history.replaceState({...history.state, particularsEntry: currentEntry}, "");
  history.scrollRestoration = "manual";
  addEventListener("scroll", scheduledSection, {passive: true});
  addEventListener("resize", scheduledSection);
  addEventListener("particulars:preferences", () => refreshVault?.());
  addEventListener("particulars:navigate", () => refreshVault?.());
  addEventListener("pageshow", scheduledSection);
  addEventListener("hashchange", () => {
    const target = anchorTarget(location.hash);
    if (target?.matches("details")) target.open = true;
    scheduledSection();
  });
  addEventListener("popstate", event => {
    rememberPosition();
    const entry = event.state || {};
    if (!entry.particularsEntry) {
      entry.particularsEntry = newEntry();
      history.replaceState(entry, "");
    }
    navigate(new URL(location.href), entry);
  });

  // Downloads, modified clicks and links opening other tabs stay native.
  for (const popup of document.querySelectorAll(".workspace-switch, .mobile-menu")) {
    document.addEventListener("pointerdown", event => {
      if (popup.open && !popup.contains(event.target)) popup.open = false;
    });
    popup.addEventListener("keydown", event => {
      if (event.key !== "Escape" || !popup.open) return;
      event.preventDefault();
      popup.open = false;
      popup.querySelector("summary").focus();
    });
    window.addEventListener("pageshow", () => { popup.open = false; });
  }
  document.addEventListener("click", event => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest("a[href]");
    const url = workspaceURL(link);
    if (!url) return;
    event.preventDefault();
    const menu = link.closest(".mobile-menu");
    if (menu) menu.open = false;
    navigate(url);
  });

  document.addEventListener("submit", async event => {
    const form = event.target;
    if (event.defaultPrevented || form.method !== "post" || !main.contains(form) ||
        (form.target && form.target !== "_self") || event.submitter?.hasAttribute("formaction")) return;
    const url = new URL(form.action);
    if (url.origin !== site.origin || !url.pathname.startsWith(site.pathname)) return;
    event.preventDefault();
    if (form.hasAttribute("aria-busy")) return;
    form.setAttribute("aria-busy", "true");
    try { await navigate(url, null, form); }
    finally { form.removeAttribute("aria-busy"); }
  });
  main.addEventListener("animationend", event => {
    if (event.target === main && event.animationName === "route-settle") main.classList.remove("route-arriving");
  });

  // Warm one likely public destination, only after a deliberate hover or keyboard focus.
  let intent;
  function warm(event) {
    if (!root.hasAttribute("data-sample-state") || navigator.connection?.saveData) return;
    const link = event.target.closest("a.nav-link, a.text-link, a.metric-card");
    if (!link || (event.relatedTarget instanceof Node && link.contains(event.relatedTarget))) return;
    clearTimeout(intent);
    const url = workspaceURL(link);
    if (url && pageKey(url) !== rendered) intent = setTimeout(() => readPage(url).catch(() => {}), 90);
  }
  document.addEventListener("pointerover", warm);
  document.addEventListener("pointerout", event => {
    if (!event.target.closest("a")?.contains(event.relatedTarget)) clearTimeout(intent);
  });
  document.addEventListener("focusin", warm);
  document.addEventListener("focusout", () => clearTimeout(intent));
  bindPage();
  const initial = anchorTarget(location.hash);
  if (initial?.matches("details")) initial.open = true;
})();
