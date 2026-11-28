/* A hosted workspace stores each decision separately, so independent tabs can review different flags. */
(() => {
  const site = new URL("../", document.currentScript.src);
  const states = {
    open: ["Open", "À vérifier"], confirmed: ["Confirmed", "Confirmé"], acknowledged: ["Acknowledged", "Pris en compte"],
    dismissed: ["Dismissed", "Écarté"], resolved: ["Fixed", "Corrigé"]
  };
  const actions = {
    confirm: {to: "confirmed", from: ["open", "acknowledged"]}, dismiss: {to: "dismissed", from: ["open", "acknowledged"]},
    resolve: {to: "resolved", from: ["confirmed", "acknowledged"]}, reopen: {to: "open", from: ["confirmed", "acknowledged", "resolved", "dismissed"]}
  };
  const language = () => document.documentElement.lang === "fr" ? 1 : 0;
  let inventory = new Map();
  let prefix;
  let lastNotice;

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
      let stored;
      try { stored = JSON.parse(localStorage.getItem(prefix + key)); } catch { /* Browser storage can be disabled. */ }
      const decision = stored && Object.hasOwn(states, stored.status) ? stored : null;
      inventory.set(String(id), {key, subject, severity, kind, status: decision?.status || original, decision});
    }
  }

  function count(selector, value) {
    for (const element of document.querySelectorAll(selector)) element.textContent = String(value);
  }

  function render() {
    if (!prefix) return;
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
      if (guide && guides?.[status]?.[lang]) {
        guide.dataset.verbatim = "";
        guide.textContent = guides[status][lang];
      }
      for (const button of row.querySelectorAll("[data-flag-action]")) button.hidden = !actions[button.dataset.flagAction]?.from?.includes(status);
    }
    board.querySelector("[data-flag-empty]").hidden = Boolean(totals[filter]);
    if (lastNotice) message(lastNotice);
  }

  function queueFor(flag) {
    return flag.status === "open" && flag.severity === "info" ? "notes" : flag.status;
  }

  function message(saved) {
    const panel = document.querySelector("[data-flag-feedback]");
    if (!panel) return;
    panel.hidden = false;
    const link = panel.querySelector("a");
    const text = panel.querySelector("[role=status]");
    if (saved.error) {
      text.textContent = ["Couldn’t save this decision. Allow browser storage and try again.", "Impossible d’enregistrer la décision. Autorisez le stockage dans le navigateur, puis réessayez."][language()];
      link.hidden = true;
    } else {
      text.textContent = language() ? "Décision enregistrée. " + states[saved.status][1] + "." : "Decision saved. " + states[saved.status][0] + ".";
      link.hash = "flag-" + saved.id;
      link.hidden = false;
    }
  }

  function refresh() {
    load();
    render();
    if (prefix || !location.pathname.startsWith(new URL("device-workspace/", site).pathname) ||
        !document.querySelector("nav.filter-tabs") || document.querySelector("[data-old-flag-pack]")) return;
    const hint = document.createElement("p");
    hint.className = "notice"; hint.dataset.oldFlagPack = "";
    hint.dataset.en = "This earlier workspace supports viewing flags. Add the original ZIP again to record decisions.";
    hint.dataset.fr = "Cet ancien espace permet de consulter les signalements. Ajoutez à nouveau le ZIP d’origine pour enregistrer des décisions.";
    hint.textContent = language() ? hint.dataset.fr : hint.dataset.en;
    const link = document.createElement("a");
    link.className = "button"; link.href = site.href; link.rel = "external";
    link.dataset.en = "Add workspace"; link.dataset.fr = "Ajouter un espace";
    link.textContent = language() ? link.dataset.fr : link.dataset.en;
    document.querySelector("nav.filter-tabs").before(hint, link);
  }

  document.addEventListener("click", event => {
    const button = event.target.closest("button[data-flag-action]");
    if (!button || !prefix) return;
    const id = button.closest("[data-flag-id]")?.dataset.flagId;
    const flag = inventory.get(id);
    const action = actions[button.dataset.flagAction];
    if (!flag || !action?.from.includes(flag.status)) return;
    try {
      localStorage.setItem(prefix + flag.key, JSON.stringify({status: action.to, reviewed_at: new Date().toISOString()}));
      lastNotice = {id, status: action.to};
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
        flag.reviewed_at = decision.reviewed_at;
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
