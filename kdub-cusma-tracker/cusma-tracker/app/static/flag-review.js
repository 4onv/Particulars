/* A hosted workspace stores each decision separately, so independent tabs can review different flags. */
(() => {
  const site = new URL("../", document.currentScript.src);
  const states = {
    open: ["Open", "À vérifier", "Abierta"], confirmed: ["Confirmed", "Confirmé", "Confirmada"],
    acknowledged: ["Acknowledged", "Pris en compte", "Revisada"], dismissed: ["Dismissed", "Écarté", "Descartada"],
    resolved: ["Fixed", "Corrigé", "Corregida"]
  };
  const actions = {
    confirm: {to: "confirmed", from: ["open", "acknowledged"]}, dismiss: {to: "dismissed", from: ["open", "acknowledged"]},
    resolve: {to: "resolved", from: ["confirmed", "acknowledged"]}, reopen: {to: "open", from: ["confirmed", "acknowledged", "resolved", "dismissed"]}
  };
  const language = () => ({fr: 1, es: 2})[document.documentElement.lang] || 0;
  const formatters = ["en-CA", "fr-CA", "es-MX"].map(locale => new Intl.DateTimeFormat(locale, {
    year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit", timeZoneName: "short"
  }));
  let inventory = new Map();
  let prefix;
  let lastNotice;

  function readDecision(key) {
    const stored = JSON.parse(localStorage.getItem(key));
    if (!stored || !Object.hasOwn(states, stored.status)) return null;
    // The first reader saved only the latest transition and its timestamp.
    const events = Array.isArray(stored.history) ? stored.history : [stored];
    const history = events.filter(event => event && Object.hasOwn(states, event.status) &&
      typeof event.reviewed_at === "string" && Number.isFinite(Date.parse(event.reviewed_at)))
      .map(({status, reviewed_at}) => ({status, reviewed_at, source: "device"}));
    return {status: stored.status, reviewed_at: history.at(-1)?.reviewed_at, history};
  }

  function load() {
    const source = document.querySelector("[data-flag-index]");
    const path = location.pathname.slice(site.pathname.length).match(/^(?:workspaces|device-workspace)\/[^/]+\//);
    prefix = source && path ? "particulars.flags:" + site.pathname + path[0] + ":" : null;
    inventory = new Map();
    if (!prefix) return;
    let rows;
    try { rows = JSON.parse(source.dataset.flagIndex); } catch { rows = null; }
    if (!Array.isArray(rows)) { prefix = null; return; }
    for (const row of rows) {
      if (!Array.isArray(row)) continue;
      const [id, key, original, subject, severity, kind] = row;
      if (!Number.isSafeInteger(id) || !/^[\da-f]{24}$/.test(key) || !Object.hasOwn(states, original)) continue;
      let decision;
      try { decision = readDecision(prefix + key); } catch { /* Browser storage can be disabled. */ }
      inventory.set(String(id), {key, subject, severity, kind, original, status: decision?.status || original, decision});
    }
  }

  function count(selector, value) {
    for (const element of document.querySelectorAll(selector)) element.textContent = String(value);
  }

  function displayDeviceHistory(row, events, lang) {
    let block = row.querySelector("[data-flag-history]");
    if (!block && events?.length) {
      // Earlier device workspaces already contain review controls. Upgrade them in place.
      block = document.createElement("div");
      block.className = "flag-history";
      block.dataset.flagHistory = "";
      const title = document.createElement("h4");
      title.dataset.en = "Decision history";
      title.dataset.fr = "Historique des décisions";
      title.dataset.es = "Historial de decisiones";
      title.textContent = title.dataset[document.documentElement.lang] || title.dataset.en;
      block.append(title, document.createElement("ol"));
      row.querySelector("[data-flag-actions]")?.append(block);
    }
    if (!block) return;
    const list = block.querySelector("ol");
    for (const old of list.querySelectorAll("[data-device-review]")) old.remove();
    for (const event of events || []) {
      const entry = document.createElement("li");
      entry.dataset.deviceReview = "";
      const label = document.createElement("b");
      label.dataset.verbatim = "";
      label.textContent = (event.status === "open" ? ["Reopened", "Rouvert", "Reabierta"] : states[event.status])[lang];
      const time = document.createElement("time");
      time.dateTime = event.reviewed_at;
      time.dataset.reviewTime = event.reviewed_at;
      time.dataset.verbatim = "";
      entry.append(label, " ", time);
      list.prepend(entry);
    }
    block.hidden = !list.childElementCount;
  }

  function formatTimes() {
    for (const element of document.querySelectorAll("time[data-review-time]")) {
      const date = new Date(element.dataset.reviewTime);
      if (Number.isNaN(+date)) continue;
      element.dateTime = date.toISOString();
      element.textContent = formatters[language()].format(date);
    }
  }

  const fold = value => value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  let previousSearch;
  const searchableRows = new WeakMap();

  // Build these controls on the client so older on-device HTML snapshots get the same search.
  function mountSearch() {
    let board = document.querySelector("[data-flag-board]");
    if (!board) {
      board = document.querySelector("nav.filter-tabs + section.panel");
      if (!board?.querySelector(".flag-cols")) return null;
      board.dataset.flagBoard = "";
      for (const row of board.querySelectorAll('details[id^="flag-"]')) row.dataset.flagId = row.id.slice(5);
    }
    const existing = board.querySelector("[data-flag-search]");
    if (existing) return existing;
    const bar = document.createElement("div");
    bar.className = "flag-search js-only";
    bar.dataset.verbatim = "";
    bar.innerHTML = `<label class="search-box">
      <svg class="icon" aria-hidden="true" focusable="false"><use></use></svg>
      <input type="search" data-flag-search></label>
      <button type="button" class="text-link" data-clear-flag-search hidden></button>
      <span class="small" data-flag-matches role="status"></span>`;
    bar.querySelector("use").setAttribute("href", new URL("static/vendor/tabler.svg#search", site).href);
    board.prepend(bar);
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.hidden = true;
    empty.dataset.flagNoMatch = "";
    empty.dataset.verbatim = "";
    board.append(empty);
    return bar.querySelector("input");
  }

  function filterBoard(board) {
    const input = board?.querySelector("[data-flag-search]");
    if (!input) return;
    const clear = board.querySelector("[data-clear-flag-search]");
    const empty = board.querySelector("[data-flag-no-match]");
    const lang = language();
    if (input.lang !== document.documentElement.lang) {
      input.lang = document.documentElement.lang;
      input.placeholder = ["Find a part, file, or finding", "Rechercher une pièce, un fichier ou un problème", "Buscar una pieza, un archivo o un hallazgo"][lang];
      input.setAttribute("aria-label", ["Search this flag list", "Rechercher dans cette liste de signalements", "Buscar en esta lista de alertas"][lang]);
      clear.textContent = ["Clear search", "Effacer la recherche", "Borrar búsqueda"][lang];
      empty.textContent = ["No matches in this tab. Try a part number or file name.",
        "Aucun résultat dans cet onglet. Essayez un numéro de pièce ou un nom de fichier.",
        "No hay coincidencias en esta pestaña. Prueba con un número de pieza o un nombre de archivo."][lang];
    }
    const terms = fold(input.value.trim()).split(/\s+/).filter(Boolean);
    let matches = 0;
    let total = 0;
    for (const row of board.querySelectorAll("[data-flag-id]")) {
      let found = true;
      if (!row.hidden && terms.length) {
        let entry = searchableRows.get(row);
        if (entry?.lang !== document.documentElement.lang) {
          const fields = row.querySelectorAll("summary .record-name, .finding-body > p, a[href*='doc/'] [data-verbatim]");
          entry = {lang: document.documentElement.lang, text: fold(Array.from(fields, field => field.textContent).join(" "))};
          searchableRows.set(row, entry);
        }
        found = terms.every(term => /^#\d+$/.test(term) ? term.slice(1) === row.dataset.flagId : entry.text.includes(term));
      }
      row.classList.toggle("flag-search-miss", !found);
      if (!row.hidden) { total++; if (found) matches++; }
    }
    clear.hidden = !input.value;
    empty.hidden = !total || !terms.length || matches > 0;
    board.querySelector("[data-flag-matches]").textContent = terms.length ? [
      `${matches} of ${total}`, `${matches} sur ${total}`, `${matches} de ${total}`
    ][language()] : "";
    if (lastNotice) message(lastNotice);
  }

  function render() {
    if (!prefix) { formatTimes(); filterBoard(document.querySelector("[data-flag-board]")); return; }
    const lang = language();
    const totals = {all: inventory.size};
    const byKind = new Map();
    const bySubject = new Map();
    for (const flag of inventory.values()) {
      const queue = queueFor(flag);
      totals[queue] = (totals[queue] || 0) + 1;
      if (queue === "open") {
        bySubject.set(flag.subject, (bySubject.get(flag.subject) || 0) + 1);
        byKind.set(flag.kind, (byKind.get(flag.kind) || 0) + 1);
      }
    }
    for (const item of document.querySelectorAll("[data-review-kind]")) {
      const n = byKind.get(item.dataset.reviewKind) || 0;
      item.hidden = !n;
      item.querySelector("b").textContent = n;
    }
    count("[data-open-flag-count]", totals.open || 0);
    for (const item of document.querySelectorAll("[data-component-flag-count]"))
      item.textContent = String(bySubject.get(item.dataset.componentFlagCount) || 0);
    let priority = 0;
    for (const link of document.querySelectorAll("[data-priority-flag]")) {
      const open = inventory.get(link.dataset.priorityFlag)?.status === "open";
      link.hidden = !open || priority >= 3;
      if (open) priority++;
    }
    const priorityEmpty = document.querySelector("[data-priority-empty]");
    if (priorityEmpty) priorityEmpty.hidden = priority > 0;
    for (const badge of document.querySelectorAll("[data-flag-status]")) {
      const status = inventory.get(badge.dataset.flagStatus)?.status;
      if (!status) continue;
      badge.className = "badge " + status;
      badge.dataset.verbatim = "";
      badge.textContent = states[status][lang];
    }
    const board = document.querySelector("[data-flag-board]");
    if (!board) return;
    let guides;
    try { guides = JSON.parse(board.dataset.flagGuides); } catch { guides = {}; }
    const filter = board.dataset.flagBoard;
    for (const tab of document.querySelectorAll("[data-flag-filter]")) tab.querySelector("span").textContent = totals[tab.dataset.flagFilter] || 0;
    for (const row of board.querySelectorAll("[data-flag-id]")) {
      const flag = inventory.get(row.dataset.flagId);
      if (!flag) continue;
      const status = flag.status;
      row.hidden = filter !== "all" && filter !== queueFor(flag);
      const guide = row.querySelector("[data-flag-guide]");
      if (guide && guides?.[status]) {
        guide.dataset.verbatim = "";
        guide.textContent = guides[status][lang] || window.ParticularsText(guides[status][0]);
      }
      displayDeviceHistory(row, flag.decision?.history, lang);
      for (const button of row.querySelectorAll("[data-flag-action]")) button.hidden = !actions[button.dataset.flagAction]?.from?.includes(status);
    }
    formatTimes();
    board.querySelector("[data-flag-empty]").hidden = Boolean(totals[filter]);
    filterBoard(board);
  }

  function queueFor(flag) {
    return flag.status === "open" && flag.severity === "info" ? "notes" : flag.status;
  }

  function offerNext(panel, saved) {
    let link = panel.querySelector("[data-flag-next]");
    let end = panel.querySelector("[data-flag-next-end]");
    if (link) link.hidden = true;
    if (end) end.hidden = true;
    if (!saved.continueQueue) return;
    const board = document.querySelector("[data-flag-board]");
    const rows = Array.from(board.querySelectorAll("[data-flag-id]"));
    const cursor = rows.findIndex(row => row.dataset.flagId === saved.id);
    if (cursor < 0) return;
    // Follow the visible table order, wrapping once when the reviewer started in the middle.
    for (let step = 1; step < rows.length; step++) {
      const row = rows[(cursor + step) % rows.length];
      if (row.hidden || row.classList.contains("flag-search-miss") ||
          !row.querySelector("summary [data-flag-status].open") || row.querySelector("summary .badge.info")) continue;
      if (!link) {
        link = document.createElement("a");
        link.className = "button primary";
        link.dataset.flagNext = "";
        panel.append(link);
      }
      link.dataset.verbatim = "";
      link.textContent = ["Review next open flag", "Vérifier le signalement suivant", "Revisar la siguiente alerta abierta"][language()];
      link.href = "#" + row.id;
      link.hidden = false;
      return;
    }
    if (!end) {
      end = document.createElement("span");
      end.className = "small";
      end.dataset.flagNextEnd = "";
      panel.append(end);
    }
    end.dataset.verbatim = "";
    end.textContent = board.querySelector("[data-flag-search]").value.trim()
      ? ["No open flags left for this search.", "Aucun autre signalement à vérifier pour cette recherche.", "No quedan alertas abiertas para esta búsqueda."][language()]
      : ["No open flags left in this list.", "Aucun autre signalement à vérifier dans cette liste.", "No quedan alertas abiertas en esta lista."][language()];
    end.hidden = false;
  }

  function message(saved) {
    const panel = document.querySelector("[data-flag-feedback]");
    if (!panel) return;
    panel.hidden = false;
    const link = panel.querySelector("a.text-link");
    const text = panel.querySelector("[role=status]");
    if (saved.error) {
      text.textContent = ["Couldn’t save this decision. Allow browser storage and try again.", "Impossible d’enregistrer la décision. Autorisez le stockage dans le navigateur, puis réessayez.", "No se pudo guardar la decisión. Permite el almacenamiento en el navegador y vuelve a intentarlo."][language()];
      link.hidden = true;
    } else {
      const lang = language();
      text.textContent = ["Decision saved. ", "Décision enregistrée. ", "Decisión guardada. "][lang] +
        states[saved.status][lang] + " · " + formatters[lang].format(new Date(saved.reviewed_at));
      link.hash = "flag-" + saved.id;
      link.hidden = false;
    }
    offerNext(panel, saved);
  }

  function refresh() {
    const input = mountSearch();
    // Carry the query across status tabs, while allowing a direct link to reveal its flag.
    const workspace = document.querySelector(".sidebar .brand")?.href;
    if (input && previousSearch?.input && previousSearch.input !== input &&
        previousSearch.workspace === workspace && (!location.hash || location.hash === "#decision-saved"))
      input.value = previousSearch.input.value;
    previousSearch = input ? {input, workspace} : null;
    const receipt = document.querySelector("[data-flag-feedback][data-reviewed-id]");
    if (receipt) {
      const {reviewedId, reviewedStatus, reviewedAt} = receipt.dataset;
      lastNotice = {id: reviewedId, status: reviewedStatus, reviewed_at: reviewedAt, continueQueue: true};
    }
    load();
    render();
    if (prefix || !location.pathname.startsWith(new URL("device-workspace/", site).pathname) ||
        !document.querySelector("nav.filter-tabs") || document.querySelector("[data-old-flag-pack]")) return;
    const hint = document.createElement("p");
    hint.className = "notice"; hint.dataset.oldFlagPack = "";
    hint.dataset.en = "This earlier workspace supports viewing flags. Add the original ZIP again to record decisions.";
    hint.dataset.fr = "Cet ancien espace permet de consulter les signalements. Ajoutez à nouveau le ZIP d’origine pour enregistrer des décisions.";
    hint.dataset.es = "Este espacio anterior permite consultar las alertas. Vuelve a agregar el ZIP original para registrar decisiones.";
    hint.textContent = hint.dataset[document.documentElement.lang] || hint.dataset.en;
    const link = document.createElement("a");
    link.className = "button"; link.href = site.href; link.rel = "external";
    link.dataset.en = "Add workspace"; link.dataset.fr = "Ajouter un espace"; link.dataset.es = "Agregar espacio de trabajo";
    link.textContent = link.dataset[document.documentElement.lang] || link.dataset.en;
    document.querySelector("nav.filter-tabs").before(hint, link);
  }

  document.addEventListener("input", event => {
    if (event.target.matches("[data-flag-search]")) filterBoard(event.target.closest("[data-flag-board]"));
  });
  document.addEventListener("click", event => {
    if (event.target.closest("[data-flag-next]") && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      const previous = lastNotice && document.getElementById("flag-" + lastNotice.id);
      if (previous) previous.open = false;
      const panel = document.querySelector("[data-flag-feedback]");
      panel.hidden = true;
      delete panel.dataset.reviewedId;
      lastNotice = null;
      // The ordinary in-page link updates history, opens the next flag and moves focus.
      return;
    }
    const clear = event.target.closest("[data-clear-flag-search]");
    if (!clear) return;
    const board = clear.closest("[data-flag-board]");
    const input = board.querySelector("[data-flag-search]");
    input.value = "";
    filterBoard(board);
    input.focus();
  });

  document.addEventListener("click", async event => {
    const button = event.target.closest("button[data-flag-action]");
    if (!button || !prefix) return;
    const id = button.closest("[data-flag-id]")?.dataset.flagId;
    const flag = inventory.get(id);
    const action = actions[button.dataset.flagAction];
    if (!flag || !action?.from.includes(flag.status)) return;
    const storageKey = prefix + flag.key;
    const save = () => {
      const current = readDecision(storageKey);
      if (!action.from.includes(current?.status || flag.original)) return;
      const decision = {status: action.to, reviewed_at: new Date().toISOString(), source: "device"};
      const history = [...(current?.history || []), decision];
      localStorage.setItem(storageKey, JSON.stringify({status: decision.status, reviewed_at: decision.reviewed_at, history}));
      const queue = button.closest("[data-flag-board]").dataset.flagBoard;
      const continueQueue = (queue === "all" || queue === "open") && queueFor(flag) === "open";
      lastNotice = {id, ...decision, continueQueue};
    };
    try {
      if (navigator.locks) await navigator.locks.request(storageKey, save);
      else save();
    } catch { lastNotice = {error: true}; }
    refresh();
    document.querySelector("[data-flag-feedback]")?.focus();
  });
  window.addEventListener("particulars:navigate", () => { lastNotice = null; refresh(); });
  window.addEventListener("particulars:preferences", render);
  window.addEventListener("pageshow", refresh);
  window.addEventListener("storage", event => { if (prefix && (!event.key || event.key.startsWith(prefix))) refresh(); });
  refresh();

  function applyToDossier(dossier) {
    const open = new Map();
    for (const flag of dossier.flags) {
      const decision = inventory.get(String(flag.id))?.decision;
      if (decision) {
        flag.status = decision.status;
        flag.review_history = [...(flag.review_history || []), ...decision.history];
        if (decision.reviewed_at) flag.reviewed_at = decision.reviewed_at;
      }
      if (flag.status === "open") {
        if (!open.has(flag.subject_ref)) open.set(flag.subject_ref, []);
        open.get(flag.subject_ref).push({kind: flag.kind, severity: flag.severity, message: flag.message});
      }
    }
    for (const input of dossier.inputs) input.open_flags = open.get(input.component) || [];
    const openFlags = dossier.flags.filter(flag => flag.status === "open");
    const notes = openFlags.filter(flag => flag.severity === "info").length;
    dossier.review_queue = {needs_review: openFlags.length - notes, file_notes: notes, all_findings: dossier.flags.length};
    if (dossier.rvc_snapshot) dossier.rvc_snapshot.open_flags = openFlags.length;
  }

  // Keep quoted commas, multiline descriptions and all original export columns intact.
  function updateCsv(source, inputs) {
    const fields = new Map(inputs.map(item => [item.component, item.open_flags.map(f => f.kind).join("; ") || "none"]));
    const rows = [];
    let row = [], value = "", quoted = false;
    for (let i = 0; i < source.length; i++) {
      const ch = source[i];
      if (ch === '"') {
        if (quoted && source[i + 1] === '"') { value += '"'; i++; }
        else quoted = !quoted;
      } else if (ch === "," && !quoted) { row.push(value); value = ""; }
      else if ((ch === "\n" || ch === "\r") && !quoted) {
        if (ch === "\r" && source[i + 1] === "\n") i++;
        row.push(value); rows.push(row); row = []; value = "";
      } else value += ch;
    }
    if (row.length || value) { row.push(value); rows.push(row); }
    const component = rows[0].indexOf("component"), flags = rows[0].indexOf("open_flags");
    for (const record of rows.slice(1)) if (fields.has(record[component])) record[flags] = fields.get(record[component]);
    const quote = cell => /[",\r\n]/.test(cell) ? '"' + cell.replaceAll('"', '""') + '"' : cell;
    return rows.map(record => record.map(quote).join(",")).join("\r\n") + "\r\n";
  }
  window.ParticularsFlagReview = {hasDecisions: () => [...inventory.values()].some(flag => flag.decision), applyToDossier, updateCsv};
})();
