(() => {
  const site = new URL("../", document.currentScript.src);
  const t = (en, fr, es) => ({fr, es})[document.documentElement.lang] || en;
  const strings = {
    title: ["Supplier follow-up", "Relance du fournisseur", "Seguimiento del proveedor"],
    list: ["Supplier follow-ups", "Relances fournisseurs", "Seguimiento de proveedores"],
    instruction: ["After you email the request, choose when to check back.", "Après avoir envoyé le courriel, choisissez la date de relance.", "Después de enviar el correo, elige cuándo volver a contactar al proveedor."],
    sent: ["Date sent", "Date d’envoi", "Fecha de envío"],
    due: ["Follow up on", "Date de relance", "Fecha de seguimiento"],
    mark: ["Mark request sent", "Marquer la demande comme envoyée", "Marcar solicitud como enviada"],
    save: ["Save follow-up date", "Enregistrer la date de relance", "Guardar fecha de seguimiento"],
    close: ["Close follow-up", "Clore la relance", "Cerrar seguimiento"],
    waiting: ["Awaiting supplier reply", "En attente de la réponse du fournisseur", "En espera de la respuesta del proveedor"],
    closed: ["Follow-up closed", "Relance close", "Seguimiento cerrado"],
    received: ["Supplier reply received", "Réponse du fournisseur reçue", "Respuesta del proveedor recibida"],
    today: ["Due today", "À relancer aujourd’hui", "Seguimiento hoy"],
    late: ["Overdue", "En retard", "Seguimiento vencido"],
    saved: ["Follow-up saved.", "Relance enregistrée.", "Seguimiento guardado."],
    error: ["Couldn’t save the follow-up. Allow browser storage and try again.", "Impossible d’enregistrer la relance. Autorisez le stockage du navigateur et réessayez.", "No se pudo guardar el seguimiento. Permite el almacenamiento del navegador y vuelve a intentarlo."],
    local: ["Saved in this browser.", "Enregistré dans ce navigateur.", "Se guarda en este navegador."]
  };
  const label = key => t(...strings[key]);
  const validDate = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    new Date(value + "T12:00:00Z").toJSON()?.slice(0, 10) === value;
  function localToday() {
    const date = new Date();
    return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-");
  }
  function formatDate(value) {
    return new Intl.DateTimeFormat(document.documentElement.lang, {dateStyle: "medium", timeZone: "UTC"}).format(new Date(value + "T12:00:00Z"));
  }
  function dueText(value) {
    const today = localToday();
    return (value < today ? label("late") : value === today ? label("today") : label("due")) + " · " + formatDate(value);
  }
  function workspacePrefix() {
    const workspace = location.pathname.slice(site.pathname.length).match(/^(?:workspaces|device-workspace)\/[^/]+\//);
    return workspace ? "particulars.followups:" + site.pathname + workspace[0] + ":" : null;
  }
  function recordFor(key) {
    try {
      const record = JSON.parse(localStorage.getItem(key));
      if (record && validDate(record.sent_on) && (!record.follow_up_on || validDate(record.follow_up_on)) &&
          typeof record.component === "string" && record.component && !/[\\/]/.test(record.component) &&
          ![".", ".."].includes(record.component) && typeof record.supplier === "string" && typeof record.invoice === "string") return record;
    } catch { /* Storage is optional on a shared device. */ }
    return null;
  }

  function refreshList(prefix) {
    const dashboard = document.querySelector("#main.dashboard");
    if (!dashboard) return;
    let section = dashboard.querySelector("[data-followup-list]");
    if (prefix) {
      let waiting = [];
      try {
        waiting = Object.keys(localStorage).filter(key => key.startsWith(prefix)).map(recordFor)
          .filter(record => record?.follow_up_on).sort((a, b) => a.follow_up_on.localeCompare(b.follow_up_on) || a.supplier.localeCompare(b.supplier));
      } catch { /* The dashboard still works if storage is disabled. */ }
      if (!section && !waiting.length) return;
      if (!section) {
        section = document.createElement("section");
        section.className = "panel followup-list";
        section.dataset.followupList = "";
        section.innerHTML = "<h2></h2><ul></ul>";
        dashboard.querySelector(".page-heading").after(section);
      }
      section.querySelector("h2").textContent = label("list");
      const list = section.querySelector("ul");
      list.replaceChildren();
      const home = document.querySelector(".brand").href;
      for (const record of waiting) {
        const row = document.createElement("li");
        row.innerHTML = "<a><span><strong></strong><small></small></span><time data-followup-due></time></a>";
        row.dataset.verbatim = "";
        row.querySelector("a").href = new URL("evidence-request/" + encodeURIComponent(record.component) + "/", home).href;
        row.querySelector("strong").textContent = record.supplier;
        row.querySelector("small").textContent = record.component + " · " + record.invoice;
        row.querySelector("time").dateTime = record.follow_up_on;
        list.append(row);
      }
      section.hidden = !waiting.length;
    }
    for (const time of section?.querySelectorAll("time[data-followup-due]") || []) {
      if (!validDate(time.dateTime)) continue;
      time.dataset.verbatim = "";
      time.textContent = dueText(time.dateTime);
      time.classList.toggle("due-now", time.dateTime <= localToday());
    }
  }

  function requestInfo(layout) {
    if (layout.dataset.followupContext) {
      try { return JSON.parse(layout.dataset.followupContext); } catch { return null; }
    }
    // Workspaces saved before follow-ups still include the cited attachment and supplier.
    const context = layout.querySelector(".request-context");
    const reference = context?.querySelector('a[href*="doc/"]')?.hash.match(/^#c(\d+)$/);
    if (!reference) return null;
    return {component: context.querySelector("dd")?.textContent.trim(), claim: reference[1],
      invoice: context.querySelector("h2")?.textContent.trim().replace(/^\S+\s+/, ""),
      supplier: document.querySelector(".page-heading p [data-verbatim]")?.textContent.trim(),
      stage: layout.querySelector(".request-compose") ? "draft" : "received"};
  }

  function mountRequest(layout, info, prefix) {
    const key = prefix + encodeURIComponent(info.component) + ":" + info.claim;
    const record = prefix ? recordFor(key) : info.record;
    if (info.stage !== "draft" && !record) return;
    if (prefix && info.stage !== "draft" && record.follow_up_on) {
      record.follow_up_on = null;
      try { localStorage.setItem(key, JSON.stringify(record)); } catch { /* A storage-disabled visit cannot change earlier reminders. */ }
    }
    let panel = layout.querySelector("[data-followup-panel]");
    const fresh = !panel;
    if (fresh) {
      panel = document.createElement("section");
      panel.className = "panel followup-panel";
      panel.dataset.followupPanel = "";
      panel.dataset.verbatim = "";
      panel.innerHTML = `<h2></h2><p data-followup-summary></p>
        <div class="followup-controls"><form method="post" class="followup-form">
          <input type="hidden" name="source_claim_id">
          <label><span></span><input type="date" name="sent_on" required></label>
          <label><span></span><input type="date" name="follow_up_on" required></label>
          <button type="submit"></button>
        </form><form method="post" class="followup-close"><input type="hidden" name="source_claim_id"><button type="submit" class="text-link"></button></form></div>
        <small data-followup-storage></small><p class="small" role="status"></p>`;
      const compose = layout.querySelector(".request-compose");
      if (compose) compose.after(panel);
      else layout.querySelector(".request-work").append(panel);
    }
    const form = panel.querySelector(".followup-form");
    const close = panel.querySelector(".followup-close");
    const sent = form.elements.sent_on, due = form.elements.follow_up_on;
    panel.querySelector("h2").textContent = label("title");
    const stage = info.stage !== "draft" ? "received" : record?.follow_up_on ? "waiting" : "closed";
    panel.querySelector("[data-followup-summary]").textContent = record
      ? [label(stage), label("sent") + " · " + formatDate(record.sent_on), ...(record.follow_up_on ? [dueText(record.follow_up_on)] : [])].join("  /  ")
      : label("instruction");
    panel.querySelector(".followup-controls").hidden = info.stage !== "draft";
    close.hidden = !record?.follow_up_on;
    sent.parentElement.hidden = Boolean(record);
    sent.previousElementSibling.textContent = label("sent");
    due.previousElementSibling.textContent = label("due");
    form.querySelector("button").textContent = label(record ? "save" : "mark");
    close.querySelector("button").textContent = label("close");
    panel.querySelector("[data-followup-storage]").textContent = prefix ? label("local") : "";
    if (fresh || panel.dataset.record !== JSON.stringify(record || null)) {
      sent.value = record?.sent_on || localToday();
      due.value = record?.follow_up_on || "";
      due.min = sent.value;
      panel.dataset.record = JSON.stringify(record || null);
    }
    if (!fresh) return;
    sent.addEventListener("input", () => { due.min = sent.value; });
    for (const [target, action] of [[form, "save"], [close, "close"]]) {
      target.elements.source_claim_id.value = info.claim;
      if (!prefix) {
        target.action = location.pathname.replace(/\/$/, "") + "/follow-up/" + action;
        continue;
      }
      target.addEventListener("submit", event => {
        event.preventDefault();
        const previous = recordFor(key);
        if (action === "close" && !previous) return;
        const updated = {component: info.component, supplier: info.supplier, invoice: info.invoice,
          sent_on: previous?.sent_on || sent.value, follow_up_on: action === "close" ? null : due.value};
        try {
          localStorage.setItem(key, JSON.stringify(updated));
          mountRequest(layout, info, prefix);
          panel.querySelector("[role=status]").textContent = label(action === "close" ? "closed" : "saved");
        } catch { panel.querySelector("[role=status]").textContent = label("error"); }
      });
    }
  }

  function refresh() {
    const prefix = workspacePrefix();
    refreshList(prefix);
    const layout = document.querySelector(".request-layout");
    if (!layout) return;
    const info = requestInfo(layout);
    if (info?.component && info.supplier && info.invoice && /^\d+$/.test(info.claim)) mountRequest(layout, info, prefix);
  }
  refresh();
  for (const name of ["particulars:navigate", "particulars:preferences", "pageshow"]) window.addEventListener(name, refresh);
  window.addEventListener("storage", event => {
    if (!event.key || event.key.startsWith("particulars.followups:")) refresh();
  });
  document.addEventListener("change", async event => {
    const picker = event.target.closest("[data-reply-file]");
    if (!picker) return;
    const file = picker.files[0];
    const status = document.querySelector("[data-file-status]");
    status.textContent = "";
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".txt") || file.size > 128000) {
      status.textContent = "Choose a .txt file with up to 32,000 characters.";
      return;
    }
    try {
      const source = await file.text();
      if (file !== picker.files[0]) return;
      if (!source.trim() || source.length > 32000 || source.includes("\u0000")) {
        status.textContent = "Choose a nonempty plain-text file with up to 32,000 characters.";
        return;
      }
      const form = picker.form;
      form.elements.text.value = source;
      if (!form.elements.title.value.trim()) form.elements.title.value = file.name.slice(0, 160);
      status.textContent = "Declaration loaded. Review the text, then save the response.";
    } catch {
      if (file === picker.files[0]) status.textContent = "The file could not be read. Paste the declaration below.";
    }
  });

  document.addEventListener("click", async event => {
    if (!event.target.closest("[data-copy-request]")) return;
    const draft = document.querySelector("[data-request-draft]");
    const status = document.querySelector("[data-copy-status]");
    const subject = draft.querySelector("[data-draft-subject]").textContent;
    const body = draft.querySelector("[data-draft-body]").textContent;
    try {
      const prefix = {en: "Subject: ", fr: "Objet : ", es: "Asunto: "}[document.documentElement.lang] || "Subject: ";
      await navigator.clipboard.writeText(prefix + subject + "\n\n" + body);
      status.textContent = "Request copied.";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(draft);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      status.textContent = "Draft selected. Use your device’s Copy command.";
    }
  });
})();
