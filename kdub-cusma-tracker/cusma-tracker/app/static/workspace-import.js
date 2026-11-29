/* Device workspaces are read locally. Only the app shell comes from Pages. */
(() => {
  const site = new URL("../", document.currentScript.src);
  const reader = new URL("device-workspace/", site);
  const databaseName = "particulars-device:" + site.pathname;
  const pick = document.getElementById("pick-pack");
  const input = document.getElementById("pack-file");
  const savedList = document.getElementById("saved-list");
  const savedArea = document.getElementById("saved-area");
  const selection = document.getElementById("choose-product");
  const products = document.getElementById("product-select");
  const cancel = document.getElementById("cancel-analysis");
  const notice = document.getElementById("pack-status");
  const revisionIntake = document.getElementById("revision-intake");
  const reportPanel = document.getElementById("revision-report");
  const revisions = window.ParticularsRevisions;
  const rivage = {slot: "rivage", workspace: "Rivage Cycle Works", product: "RC-P18", archive: "rivage.zip"};
  const dropHint = document.querySelector(".entry-drop-hint");
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const MB = 1024 * 1024;
  let db;
  let library = [];
  let analysis;
  let busy = false;
  let message;
  let comparisonBase, visibleReport, routeGeneration = 0;

  const workspaceURL = meta => meta.slot === rivage.slot ? new URL("workspaces/rivage/", site) : new URL(meta.slot + "/", reader);
  const findWorkspace = slot => slot === rivage.slot ? rivage : library.find(item => item.slot === slot);

  function t(en, fr, es) {
    return ({en, fr, es})[document.documentElement.lang] ?? en;
  }

  function announce(en, fr, es) {
    message = [en, fr, es];
    notice.textContent = t(...message);
  }

  function showSaved() {
    savedList.replaceChildren();
    savedArea.hidden = !library.length;
    for (const meta of library) {
      const row = document.createElement("div");
      row.className = "saved-row";
      const link = document.createElement("a");
      link.href = new URL(meta.slot + "/", reader);
      link.dataset.slot = meta.slot;
      const text = document.createElement("span");
      const name = document.createElement("strong");
      name.textContent = meta.workspace;
      const details = document.createElement("small");
      details.textContent = [meta.product, meta.archive, meta.materials + t(" materials", " matières", " materiales"), meta.documents + t(" documents", " documents", " documentos")].filter(Boolean).join(" · ");
      text.append(name, details);
      if (meta.previousSlot || library.some(item => item.previousSlot === meta.slot)) {
        const date = document.createElement("small");
        date.textContent = new Intl.DateTimeFormat(document.documentElement.lang, {dateStyle:"medium", timeStyle:"short"}).format(meta.updated);
        text.append(date);
      }
      link.append(text);
      const actions = document.createElement("div");
      actions.className = "saved-actions";
      const compare = document.createElement("a");
      compare.href = "#compare-" + meta.slot;
      compare.textContent = t("Compare replacement ZIP", "Comparer un ZIP mis à jour", "Comparar ZIP actualizado");
      actions.append(compare);
      if (meta.previousSlot && findWorkspace(meta.previousSlot)) {
        const result = document.createElement("a");
        result.href = "#comparison-" + meta.slot;
        result.textContent = t("View comparison", "Voir la comparaison", "Ver comparación");
        actions.append(result);
      }
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "entry-forget";
      remove.dataset.remove = meta.slot;
      remove.textContent = t("Remove", "Retirer", "Quitar");
      remove.setAttribute("aria-label", remove.textContent + " " + meta.workspace + " " + meta.product);
      actions.append(remove);
      row.append(link, actions);
      savedList.append(row);
    }
  }

  function setBusy(value) {
    busy = value;
    pick.disabled = value;
    document.getElementById("revision-cancel").disabled = value;
    document.getElementById("scan-ocr").disabled = value;
    savedList.inert = value;
  }

  function requestResult(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  function storage() {
    if (!db) {
      const open = indexedDB.open(databaseName, 1);
      open.onupgradeneeded = () => {
        for (const key of ["files", "meta"]) {
          if (!open.result.objectStoreNames.contains(key)) open.result.createObjectStore(key);
        }
      };
      db = requestResult(open).catch(error => { db = null; throw error; });
    }
    return db;
  }

  async function replaceFiles(slot, files, meta) {
    const connection = await storage();
    const tx = connection.transaction(["files", "meta"], "readwrite");
    const done = new Promise((resolve, reject) => {
      tx.oncomplete = resolve;
      tx.onabort = () => reject(tx.error || new Error("storage"));
    });
    const store = tx.objectStore("files");
    store.delete(IDBKeyRange.bound([slot], [slot, []]));
    for (const [path, content] of Object.entries(files)) store.put(content, [slot, decodeURIComponent(path)]);
    const metadata = tx.objectStore("meta");
    if (meta?.previousSlot && meta.previousSlot !== rivage.slot) {
      const parent = metadata.get(meta.previousSlot);
      parent.onsuccess = () => { if (!parent.result) tx.abort(); };
    }
    if (meta) metadata.put(meta, slot);
    else metadata.delete(slot);
    return done;
  }

  async function readDossier(meta) {
    let source;
    if (meta.slot === rivage.slot) {
      const response = await fetch(new URL(revisions.dossierPath, workspaceURL(meta)));
      if (response.ok) source = await response.text();
    } else {
      const connection = await storage();
      source = await requestResult(connection.transaction("files").objectStore("files").get([meta.slot, revisions.dossierPath]));
    }
    return revisions.parse(source, meta.product);
  }

  function displayTarget() {
    revisionIntake.hidden = !comparisonBase;
    if (!comparisonBase) return;
    document.getElementById("revision-target").textContent =
      t("Compare with ", "Comparer avec ", "Comparar con ") + (comparisonBase.archive || comparisonBase.workspace) + " · " + comparisonBase.product;
    document.getElementById("revision-example").hidden = comparisonBase.slot !== rivage.slot;
  }

  async function revisionRoute() {
    const generation = ++routeGeneration;
    const match = /^#(compare|comparison)-([a-z0-9-]+)$/i.exec(location.hash);
    const selected = match && findWorkspace(match[2]);
    const earlier = selected?.previousSlot && findWorkspace(selected.previousSlot);
    comparisonBase = match?.[1] === "compare" ? selected : null;
    visibleReport = null;
    reportPanel.hidden = true;
    displayTarget();
    if (!match) return;
    try {
      if (!selected) throw new Error("revision-dossier");
      if (comparisonBase) {
        if (selected.settings) {
          document.getElementById("column-aliases").value = selected.settings.columns || "";
          document.getElementById("supplier-aliases").value = selected.settings.suppliers || "";
          document.getElementById("scan-ocr").checked = selected.settings.ocr === true;
        }
        pick.focus();
        revisionIntake.scrollIntoView({block:"center"});
        return;
      }
      if (!earlier) throw new Error("revision-dossier");
      const [before, after] = await Promise.all([readDossier(earlier), readDossier(selected)]);
      if (generation !== routeGeneration) return;
      visibleReport = {previous:earlier, latest:selected, before, after, baseURL:workspaceURL(earlier), latestURL:workspaceURL(selected)};
      revisions.render(reportPanel, visibleReport);
      reportPanel.focus({preventScroll:true});
      reportPanel.scrollIntoView({block:"start"});
    } catch (error) {
      if (generation === routeGeneration) { showError(error); notice.scrollIntoView({block:"center"}); }
    }
  }

  async function workerReady() {
    if (!navigator.serviceWorker) throw new Error("worker");
    const reg = await navigator.serviceWorker.register(new URL("service-worker.js", site), {updateViaCache: "none"});
    reg.update().catch(() => {});
    const deadline = Date.now() + 30000;
    while (Date.now() < deadline) {
      const worker = navigator.serviceWorker.controller;
      if (worker) {
        const channel = new MessageChannel();
        const reply = new Promise(resolve => { channel.port1.onmessage = event => resolve(event.data?.version === 1); });
        worker.postMessage({type: "device-workspace-capability"}, [channel.port2]);
        const ready = await Promise.race([reply, sleep(550).then(() => false)]);
        channel.port1.close();
        if (ready) return;
      }
      await sleep(150);
    }
    throw new Error("worker");
  }

  function validPath(path) {
    if (!path || path.length > 1200) return false;
    try {
      for (const segment of path.split("/")) {
        const value = decodeURIComponent(segment);
        if (!value || value === "." || value === ".." || /[\\/:?#\x00-\x1f]/.test(value)) return false;
      }
    } catch { return false; }
    return path === "index.html" || path.endsWith("/index.html") || /^downloads\/particulars-dossier\.(csv|json)$/.test(path);
  }

  const tags = "a article aside b blockquote br button caption circle code col colgroup dd details div dl dt ellipse em fieldset figcaption figure footer g h1 h2 h3 h4 header hr i input label legend li main mark nav ol option p path polygon pre section select small span strong summary sup svg table tbody td template textarea th thead time tr ul use".split(" ");
  const attrs = "aria-live checked class colspan cx cy d datetime disabled download fill focusable for height hidden href id lang maxlength name open placeholder points r rel required role rowspan rx ry scope selected stroke stroke-linecap stroke-linejoin stroke-width style tabindex title translate type value viewBox width x y".split(" ");
  let sourcePage, activeReader;
  const config = {ALLOWED_TAGS: ["body", ...tags], ALLOWED_ATTR: attrs, RETURN_DOM: true};
  const assetHead = document.getElementById("reader-head").content.cloneNode(true);
  for (const element of assetHead.querySelectorAll("[src], [href]")) {
    const attr = element.hasAttribute("src") ? "src" : "href";
    element.setAttribute(attr, new URL(element.getAttribute(attr), site).pathname +
      new URL(element.getAttribute(attr), site).search);
  }
  const headContainer = document.createElement("template");
  headContainer.content.append(assetHead);
  const headMarkup = headContainer.innerHTML;

  function localURL(raw, tag) {
    try {
      const url = new URL(raw, sourcePage);
      if (url.origin !== site.origin || url.username || url.password || url.search) return null;
      if (tag === "use" && url.pathname === site.pathname + "static/vendor/tabler.svg" && /^#[\w-]+$/.test(url.hash)) return url.pathname + url.hash;
      if (tag !== "a") return null;
      if (url.pathname.startsWith(reader.pathname)) {
        if (raw.startsWith("#")) return url.hash;
        return activeReader.pathname + url.pathname.slice(reader.pathname.length) + url.hash;
      }
      if ([site.pathname, site.pathname + "workspaces/bramhaven/", site.pathname + "workspaces/rivage/"].includes(url.pathname)) return url.pathname + (url.hash === "#tour" ? "#tour" : "");
    } catch { /* Invalid resource reference. */ }
    return null;
  }

  if (window.DOMPurify?.isSupported) DOMPurify.addHook("uponSanitizeAttribute", (element, attr) => {
    if (attr.attrName === "href") {
      const safe = localURL(attr.attrValue, element.localName);
      if (safe) attr.attrValue = safe; else attr.keepAttr = false;
    }
    if (attr.attrName === "style") {
      attr.attrValue = attr.attrValue.split(";").map(rule => rule.trim()).filter(rule =>
        /^(?:width|--(?:end-[a-z]+|bar-(?:base|size)|flag-[xy])):\s*-?\d+(?:\.\d+)?%$/.test(rule) ||
        /^--flag-color:\s*#[0-9a-f]{6}$/i.test(rule)).join(";");
    }
  });

  function preparePage(markup, path) {
    // Parse without a browsing context. Supplier text stays inert even in malformed files.
    const doc = document.implementation.createHTMLDocument("");
    doc.documentElement.innerHTML = markup;
    const context = doc.body.querySelector("script[type='application/json'][data-ask-context]");
    if (context) {
      const data = doc.createElement("span");
      data.hidden = true;
      data.setAttribute("data-ask-context", "");
      data.textContent = JSON.stringify(JSON.parse(context.textContent));
      context.replaceWith(data);
    }
    sourcePage = new URL(path, reader);
    const title = document.createElement("title");
    title.textContent = doc.title || "Particulars";
    for (const lang of ["en", "fr", "es"]) {
      const translated = doc.querySelector("title")?.dataset[lang];
      if (translated) title.dataset[lang] = translated;
    }
    const body = DOMPurify.sanitize(doc.body.innerHTML, config);
    if (!body.querySelector("#main") || !body.querySelector(".topbar")) throw new Error("format");
    const view = path === "index.html" ? "overview" : "record";
    return '<!doctype html><html lang="en" data-view="' + view + '"><head>' + headMarkup + title.outerHTML + "</head><body>" + body.innerHTML + "</body></html>";
  }

  async function install(pack, archive, requestedBase) {
    if (pack.format !== "particulars-workspace" || pack.version !== 1 ||
        typeof pack.workspace !== "string" || typeof pack.product !== "string" ||
        ![pack.documents, pack.materials].every(n => Number.isSafeInteger(n) && n >= 0) ||
        !pack.files || typeof pack.files !== "object" || Array.isArray(pack.files) || !Object.hasOwn(pack.files, "index.html")) throw new Error("format");
    const keys = Object.keys(pack.files);
    if (keys.length > 15000 || !keys.every(validPath) || new Set(keys.map(decodeURIComponent)).size !== keys.length) throw new Error("format");
    let existing = requestedBase || library.find(meta => meta.workspace === pack.workspace && meta.product === pack.product);
    if (existing) {
      if (existing.product !== pack.product) throw new Error("revision-product");
      try {
        await readDossier(existing);
        revisions.parse(pack.files[revisions.dossierPath], pack.product);
      } catch (error) {
        // A regular import of an older prepared pack can still open as its own workspace.
        if (requestedBase || error.message !== "revision-dossier") throw error;
        existing = null;
      }
    }
    const slot = crypto.randomUUID();
    activeReader = new URL(slot + "/", reader);
    let lastPaint = performance.now();
    for (let index = 0; index < keys.length; index++) {
      const path = keys[index];
      const content = pack.files[path];
      if (typeof content !== "string") throw new Error("format");
      if (path.endsWith(".html")) pack.files[path] = preparePage(content, path);
      if (performance.now() - lastPaint > 75) {
        const progress = Math.round(100 * (index + 1) / keys.length) + "%";
        announce("Preparing evidence pages · " + progress, "Préparation des pages de justificatifs · " + progress, "Preparando las páginas de evidencia · " + progress);
        await sleep(0);
        lastPaint = performance.now();
      }
    }
    await workerReady();
    const {product, materials, documents} = pack;
    const meta = {workspace:existing?.workspace || pack.workspace, product, materials, documents, slot, archive, updated:Date.now(),
      settings:{columns:document.getElementById("column-aliases").value, suppliers:document.getElementById("supplier-aliases").value, ocr:document.getElementById("scan-ocr").checked}};
    if (existing) meta.previousSlot = existing.slot;
    await replaceFiles(slot, pack.files, meta);
    if (existing) {
      library.unshift(meta);
      showSaved();
      announce("Updated ZIP saved on this device.", "ZIP mis à jour enregistré sur cet appareil.", "ZIP actualizado guardado en este dispositivo.");
      location.hash = "comparison-" + slot;
    } else location.assign(activeReader.href + "#tour");
  }

  function showError(error) {
    notice.classList.toggle("is-error", error.message !== "cancel");
    if (error.message === "type") announce("Bad file type. Choose a ZIP file.", "Type de fichier non valide. Choisissez un fichier ZIP.", "Tipo de archivo no válido. Elige un archivo ZIP.");
    else if (error.message === "count") announce("Choose one ZIP file at a time.", "Choisissez un seul fichier ZIP à la fois.", "Elige un solo archivo ZIP a la vez.");
    else if (error.message === "worker") announce("Open this page in a current browser with local storage enabled, then try again.", "Ouvrez cette page dans un navigateur à jour avec le stockage local activé, puis réessayez.", "Abre esta página en un navegador actualizado con el almacenamiento local habilitado y vuelve a intentarlo.");
    else if (error.message === "size" || error.name === "QuotaExceededError") announce("This workspace exceeds the browser’s storage limit. Open it in the local tracker.", "Cet espace dépasse la capacité de stockage du navigateur. Ouvrez-le dans l’application locale.", "Este espacio de trabajo supera el límite de almacenamiento del navegador. Ábrelo en la aplicación local.");
    else if (error.message === "mapping") announce("Use one mapping per line, in the form field = source heading.", "Inscrivez une correspondance par ligne sous la forme champ = en-tête source.", "Escribe una correspondencia por línea con el formato campo = encabezado de origen.");
    else if (error.message === "cancel") announce("Analysis cancelled.", "Analyse annulée.", "Análisis cancelado.");
    else if (error.message === "revision-product") announce("Choose the updated full ZIP for the same assembly.", "Choisissez le ZIP complet mis à jour pour le même assemblage.", "Elige el ZIP completo actualizado del mismo ensamble.");
    else if (error.message === "revision-dossier") announce("This comparison needs both saved versions and their evidence dossiers. Reopen or reimport the earlier ZIP.", "Cette comparaison nécessite les deux versions et leurs dossiers de justificatifs. Rouvrez ou réimportez le premier ZIP.", "Esta comparación requiere las dos versiones y sus expedientes. Vuelve a abrir o importar el ZIP anterior.");
    else if (error.message === "runtime") announce("The analysis engine could not start. Reconnect, reload this page and try again.", "Le moteur d’analyse n’a pas démarré. Reconnectez-vous, rechargez la page et réessayez.", "El motor de análisis no pudo iniciarse. Vuelve a conectarte, recarga la página e inténtalo de nuevo.");
    else announce("This workspace could not be opened. Check the ZIP and try again.", "Impossible d’ouvrir cet espace. Vérifiez le ZIP, puis réessayez.", "No se pudo abrir este espacio de trabajo. Revisa el ZIP e inténtalo de nuevo.");
  }

  function mappings(id) {
    const result = Object.create(null);
    for (const line of document.getElementById(id).value.split("\n").filter(value => value.trim())) {
      const equal = line.indexOf("=");
      const field = line.slice(0, equal).trim();
      const heading = line.slice(equal + 1).trim();
      if (equal <= 0 || !field || !heading || Object.hasOwn(result, field)) throw new Error("mapping");
      result[field] = heading;
    }
    return result;
  }

  function options() {
    return {name: document.getElementById("company-name").value.trim(), bom_columns: mappings("column-aliases"),
      supplier_aliases: mappings("supplier-aliases"), ocr: document.getElementById("scan-ocr").checked};
  }

  const stages = {
    loading: ["Loading the local analysis engine…", "Chargement du moteur d’analyse local…", "Cargando el motor de análisis local…"],
    reading: ["Indexing the archive…", "Indexation de l’archive…", "Indexando el archivo…"],
    ocr: ["Reading scanned pages on this device…", "Reconnaissance du texte numérisé sur cet appareil…", "Leyendo las páginas escaneadas en este dispositivo…"],
    extracting: ["Extracting evidence and source passages…", "Extraction des justificatifs et des passages sources…", "Extrayendo la evidencia y los fragmentos de las fuentes…"],
    matching: ["Matching suppliers, materials and countries…", "Rapprochement des fournisseurs, des matières et des pays…", "Relacionando proveedores, materiales y países…"],
    rendering: ["Building the evidence workspace…", "Création de l’espace de justificatifs…", "Creando el espacio de trabajo con la evidencia…"]
  };

  function analyze(file, baseline) {
    const settings = options();
    if (baseline) { settings.name = baseline.workspace; settings.product = baseline.product; }
    const worker = new Worker(new URL(document.body.dataset.importWorker || "static/import-worker.js", site), {type: "module"});
    return new Promise((resolve, reject) => {
      analysis = {worker, reject};
      cancel.hidden = false;
      worker.onerror = () => reject(new Error("runtime"));
      worker.onmessage = async ({data}) => {
        if (data.type === "progress") {
          const stage = ({unpack:"reading", index:"reading", extract:"extracting", reconcile:"matching", render:"rendering"})[data.stage] || data.stage;
          const labels = stages[stage] || stages.extracting;
          const counts = data.total ? " " + data.current + "/" + data.total : "";
          announce(...labels.map(label => label + counts));
        } else if (data.type === "products") {
          if (baseline && !data.products.includes(baseline.product)) { reject(new Error("revision-product")); return; }
          products.replaceChildren(...data.products.map(code => new Option(code, code)));
          selection.hidden = false;
          products.focus();
          announce("This archive contains multiple assemblies. Choose one to continue.", "Cette archive contient plusieurs assemblages. Choisissez celui à analyser.", "Este archivo contiene varios ensambles. Elige uno para continuar.");
        } else if (data.type === "done") {
          cancel.hidden = true;
          resolve(data.pack);
        } else if (data.type === "error") {
          const err = new Error("analysis");
          err.code = data.code;
          err.detail = String(data.message || "").slice(0, 600);
          err.headers = data.headers;
          err.issues = data.issues;
          if (data.code === "mapping_required") document.querySelector(".import-options").open = true;
          reject(err);
        }
      };
      announce(...stages.loading);
      worker.postMessage({type: "analyze", file, ...settings});
    }).finally(() => {
      worker.terminate(); analysis = null; cancel.hidden = true; selection.hidden = true;
    });
  }

  document.getElementById("analyze-product").addEventListener("click", () => {
    if (!analysis) return;
    try {
      analysis.worker.postMessage({type: "select", product: products.value, ...options()});
      selection.hidden = true; announce(...stages.matching);
    } catch (error) { showError(error); }
  });
  cancel.addEventListener("click", () => analysis?.reject(new Error("cancel")));
  async function openFiles(files) {
    if (busy || !files.length) return;
    setBusy(true);
    const baseline = comparisonBase;
    notice.classList.remove("is-error");
    try {
      if (files.some(file => !/\.zip$/i.test(file.name))) throw new Error("type");
      if (files.length !== 1) throw new Error("count");
      const [file] = files;
      const header = await file.slice(0, 4).arrayBuffer();
      // The ZIP local file header or the empty-archive end-of-directory record.
      if (header.byteLength < 4 || ![0x04034b50, 0x06054b50].includes(new DataView(header).getUint32(0, true))) throw new Error("type");
      if (!window.DOMPurify?.isSupported || !window.indexedDB || !navigator.serviceWorker) throw new Error("worker");
      if (file.size > 256 * MB) throw new Error("size");
      await install(await analyze(file, baseline), file.name, baseline);
    } catch (error) {
      if (error.message === "analysis") {
        notice.classList.add("is-error");
        const headers = error.headers?.slice(0,12).join(", ");
        if (error.code === "bad_zip") showError(new Error("type"));
        else if (error.code === "mapping_required" && error.issues?.length) {
          const problems = lang => error.issues.map(issue => issue.file + " · p. " + issue.page + " — " + (issue[lang] || issue.en)).join(" ");
          announce(problems("en") + " Check the source or the column mapping, then choose the ZIP again.",
            problems("fr") + " Vérifiez le fichier ou la correspondance des colonnes, puis choisissez à nouveau le ZIP.",
            problems("es") + " Revisa el archivo o la correspondencia de columnas y vuelve a elegir el ZIP.");
        }
        else if (error.code === "mapping_required") {
          announce("Map the assembly, part number and quantity under Optional import settings, then select the ZIP again." + (headers ? " Detected headings: " + headers : ""),
            "Indiquez l’assemblage, le numéro de pièce et la quantité dans les réglages d’import, puis sélectionnez à nouveau le ZIP." + (headers ? " En-têtes détectés : " + headers : ""),
            "Asigna las columnas de ensamble, número de pieza y cantidad en los ajustes de importación y vuelve a elegir el ZIP." + (headers ? " Encabezados detectados: " + headers : ""));
        } else if (error.code === "runtime_unavailable") showError(new Error("runtime"));
        else announce("Could not analyze this archive. " + error.detail, "Impossible d’analyser cette archive. Vérifiez le ZIP et la nomenclature. " + error.detail,
          "No se pudo analizar el archivo. Revisa el ZIP y la lista de materiales. " + (window.ParticularsText?.(error.detail) || error.detail));
      } else showError(error);
    } finally { setBusy(false); }
  }
  pick.addEventListener("click", () => input.click());
  input.addEventListener("change", () => {
    const files = Array.from(input.files);
    input.value = "";
    openFiles(files);
  });

  // Listen at the window so a file dropped on the illustration or header also opens.
  const draggingFiles = event => Array.from(event.dataTransfer?.types || []).includes("Files");
  let dragDepth = 0;
  function leaveDropTarget() {
    dragDepth = 0;
    dropHint.hidden = true;
  }
  window.addEventListener("dragenter", event => {
    if (!draggingFiles(event)) return;
    event.preventDefault();
    dragDepth++;
    if (!busy) dropHint.hidden = false;
  });
  window.addEventListener("dragover", event => {
    if (!draggingFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = busy ? "none" : "copy";
  });
  window.addEventListener("dragleave", event => {
    if (!draggingFiles(event) || !dragDepth) return;
    if (--dragDepth === 0) leaveDropTarget();
  });
  window.addEventListener("dragend", leaveDropTarget);
  window.addEventListener("blur", leaveDropTarget);
  window.addEventListener("drop", event => {
    leaveDropTarget();
    if (!draggingFiles(event)) return;
    event.preventDefault();
    if (busy) return;
    document.querySelector("#intro[open]")?.close();
    const files = Array.from(event.dataTransfer.files);
    const target = document.getElementById("zip-intake");
    target.scrollIntoView({block:"nearest"});
    if (files.length) openFiles(files);
    else showError(new Error("type"));
  });
  savedList.addEventListener("click", async event => {
    const action = event.target.closest("[data-remove], [data-slot]");
    if (!action || busy || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    setBusy(true);
    try {
      if (action.dataset.slot) { await workerReady(); location.assign(action.href); return; }
      if (!confirm(t("Remove this workspace from this browser?", "Retirer cette copie de ce navigateur ?", "¿Quitar este espacio de trabajo de este navegador?"))) return;
      await replaceFiles(action.dataset.remove, {}, null);
      try {
        const suffix = new URL(action.dataset.remove + "/", reader).pathname + ":";
        const prefixes = ["particulars.flags:", "particulars.followups:"].map(name => name + suffix);
        Object.keys(localStorage).filter(key => prefixes.some(prefix => key.startsWith(prefix))).forEach(key => localStorage.removeItem(key));
      } catch { /* The workspace can be removed when preferences storage is disabled. */ }
      library = library.filter(meta => meta.slot !== action.dataset.remove);
      showSaved();
      if ([comparisonBase?.slot, visibleReport?.previous.slot, visibleReport?.latest.slot].includes(action.dataset.remove)) location.hash = "saved-area";
    } catch (error) { showError(error); } finally { setBusy(false); }
  });
  window.addEventListener("particulars:preferences", () => {
    showSaved(); displayTarget();
    if (visibleReport) revisions.render(reportPanel, visibleReport);
    if (message) announce(...message);
  });
  window.addEventListener("hashchange", revisionRoute);
  savedList.addEventListener("click", event => {
    const link = event.target.closest('a[href^="#"]');
    if (link && link.hash === location.hash && !busy && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      revisionRoute();
    }
  });
  document.getElementById("revision-cancel").addEventListener("click", () => { location.hash = "saved-area"; });
  async function restore() {
    if (!window.indexedDB || busy) return;
    try {
      const connection = await storage();
      const all = await requestResult(connection.transaction("meta").objectStore("meta").getAll());
      if (!busy) { library = all.filter(meta => meta.slot).sort((a,b) => b.updated - a.updated); showSaved(); await revisionRoute(); }
    } catch { /* Public sample links remain available when local storage is disabled. */ }
  }
  window.addEventListener("pageshow", restore);
  restore();
})();
