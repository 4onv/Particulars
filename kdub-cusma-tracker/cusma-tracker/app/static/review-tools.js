/* Read citations beside the finding that led to them. Source content is copied as text. */
(() => {
  const t = (en, fr, es) => ({en, fr, es})[document.documentElement.lang] ?? en;
  let dialog, links, index, origin, request;

  const validId = id => /^[1-9]\d{0,15}$/.test(id || "");

  function boardLink(id) {
    const link = document.querySelector(".sidebar [data-open-flag-count]")?.closest("a");
    if (!link || !validId(id)) return null;
    const url = new URL(link.href);
    if (url.pathname.endsWith("/flags/")) url.pathname += "all/";
    else url.searchParams.set("status", "all");
    url.hash = "flag-" + id;
    return url;
  }

  function annotate(link, id) {
    if (!validId(id) || !link.hasAttribute("href")) return;
    // Template links are relative to their owning page until the assistant renders them.
    const url = new URL(link.getAttribute("href"), location.href);
    const workspace = document.querySelector(".sidebar .brand");
    if (!workspace || url.origin !== location.origin || !url.pathname.startsWith(new URL(workspace.href).pathname)) return;
    if (!/\/doc\/\d+(?:\/|$)/.test(url.pathname) && !(/\/input\//.test(url.pathname) && url.hash === "#compare-sources")) return;
    url.searchParams.set("fromFlag", id);
    link.setAttribute("href", url.href);
  }

  function bindFlagContext() {
    for (const row of document.querySelectorAll('details[id^="flag-"]')) {
      for (const link of row.querySelectorAll("a[href]")) annotate(link, row.id.slice(5));
    }
    const id = new URL(location.href).searchParams.get("fromFlag");
    const back = boardLink(id);
    const main = document.getElementById("main");
    if (main?.querySelector(".doc-title") && !main.querySelector("[data-document-flags]") && location.pathname.includes("/device-workspace/")) {
      addSavedDocumentLookup(main);
    }
    if (!back || !main || !main.querySelector(".doc-title, #compare-sources, #evidence-assistant")) return;
    for (const link of main.querySelectorAll("a[href]")) annotate(link, id);
    for (const ref of main.querySelectorAll("template[data-ask-reference]")) {
      for (const link of ref.content.querySelectorAll("a[href]")) annotate(link, id);
    }
    if (main.querySelector("[data-return-flag]")) return;
    const a = document.createElement("a");
    a.className = "return-flag";
    a.dataset.returnFlag = id;
    a.href = back.href;
    a.dataset.en = "← Back to flag #" + id;
    a.dataset.fr = "← Retour au signalement nº " + id;
    a.dataset.es = "← Volver a la alerta n.º " + id;
    a.textContent = t(a.dataset.en, a.dataset.fr, a.dataset.es);
    main.prepend(a);
  }
  function addSavedDocumentLookup(main) {
    const all = boardLink("1");
    if (!all) return;
    all.hash = "";
    const documentPath = location.pathname.match(/^(.*\/doc\/\d+)(?:\/|$)/)?.[1];
    const panel = document.createElement("details");
    panel.className = "panel";
    panel.dataset.documentFlags = "";
    const summary = document.createElement("summary");
    summary.dataset.en = "Flags citing this document";
    summary.dataset.fr = "Signalements citant ce document";
    summary.dataset.es = "Alertas que citan este documento";
    summary.textContent = t(summary.dataset.en, summary.dataset.fr, summary.dataset.es);
    panel.append(summary);
    main.querySelector(".page-heading")?.after(panel);
    // Older device snapshots contain the original flag links but no document index.
    // Resolve only explicit citations inside this workspace when the reviewer asks.
    panel.addEventListener("toggle", async () => {
      if (!panel.open || panel.dataset.loading) return;
      panel.dataset.loading = "true";
      const note = document.createElement("p");
      note.setAttribute("role", "status");
      note.textContent = t("Reading saved flags…", "Lecture des signalements enregistrés…", "Leyendo las alertas guardadas…");
      panel.append(note);
      try {
        const response = await fetch(all);
        if (!response.ok) throw Error();
        const board = new DOMParser().parseFromString(await response.text(), "text/html");
        if (!board.querySelector(".filter-tabs")) throw Error();
        for (const row of board.querySelectorAll('details[id^="flag-"]')) {
          const cited = [...row.querySelectorAll(".finding-body a[href]")].some(a => {
            const href = new URL(a.getAttribute("href"), all);
            return href.origin === all.origin && documentPath && (href.pathname === documentPath || href.pathname.startsWith(documentPath + "/"));
          });
          if (!cited || !validId(row.id.slice(5))) continue;
          const link = document.createElement("a");
          link.className = "compact-row";
          link.href = all.href + "#" + row.id;
          const label = row.querySelector("summary strong")?.textContent.trim() || "";
          link.textContent = "#" + row.id.slice(5) + " · ";
          const name = document.createElement("span");
          window.ParticularsSetText(name, label);
          link.append(name);
          panel.append(link);
        }
        note.dataset.es = "Esta copia muestra las citas directas. Vuelve a importar el ZIP original para incluir los documentos de respaldo de cada hallazgo.";
        note.dataset.en = "This saved copy shows direct citations. Reimport the original ZIP to include supporting documents for each finding.";
        note.dataset.fr = "Cette copie affiche les citations directes. Réimportez le ZIP d’origine pour inclure les pièces justificatives de chaque signalement.";
      } catch {
        note.dataset.es = "No se pudo leer la lista de alertas guardadas. Vuelve a abrir esta sección para intentarlo de nuevo.";
        note.dataset.en = "The saved flag list could not be read. Reopen this section to try again.";
        note.dataset.fr = "Impossible de lire les signalements enregistrés. Rouvrez cette section pour réessayer.";
        delete panel.dataset.loading;
        panel.addEventListener("toggle", () => note.remove(), {once: true});
      }
      note.textContent = t(note.dataset.en, note.dataset.fr, note.dataset.es);
    });
  }
  bindFlagContext();
  window.addEventListener("particulars:navigate", bindFlagContext);

  function sourceGroup(link) {
    const url = new URL(link.href);
    const workspace = document.querySelector(".sidebar .brand");
    if (!workspace || url.origin !== location.origin || !url.pathname.startsWith(new URL(workspace.href).pathname)
        || !/\/doc\/\d+(?:\/|$)/.test(url.pathname) || url.hash === "#import-mapping") return null;
    return link.closest(".ask-source-list, #compare-sources, .country-sources")
      || link.closest(".evidence-row")?.closest("section")
      || link.closest(".finding-body");
  }

  function createReader() {
    dialog = document.createElement("dialog");
    dialog.className = "source-reader";
    dialog.setAttribute("aria-labelledby", "source-reader-title");
    dialog.dataset.verbatim = "";
    dialog.innerHTML = `<div class="reader-layout">
      <header class="reader-head"><span class="review-kicker" data-reader-count></span>
        <button type="button" class="button ghost" data-reader-close autofocus></button></header>
      <h2 id="source-reader-title" data-reader-title></h2>
      <blockquote class="reader-quote" data-reader-quote hidden></blockquote>
      <details class="reader-flags" hidden><summary data-reader-flag-count></summary><ul></ul></details>
      <div class="reader-source-tools"><div class="reader-source-head"><div class="reading-label" data-reader-label role="status"></div>
        <button type="button" class="text-link" data-reader-copy hidden></button></div>
        <span class="small" role="status" data-reader-copy-status></span>
        <textarea data-reader-manual-copy hidden readonly rows="3"></textarea></div>
      <div class="reader-scroll" tabindex="0"><pre data-reader-content></pre></div>
      <footer class="reader-foot"><div class="reader-arrows"><button type="button" class="button ghost" data-reader-prev></button>
        <button type="button" class="button ghost" data-reader-next></button></div>
        <a class="text-link" data-reader-full target="_blank" rel="noopener"></a></footer></div>`;
    document.body.append(dialog);
    dialog.querySelector("[data-reader-close]").onclick = () => dialog.close();
    dialog.querySelector("[data-reader-prev]").onclick = () => read(index - 1);
    dialog.querySelector("[data-reader-next]").onclick = () => read(index + 1);
    dialog.querySelector("[data-reader-copy]").onclick = copyCitation;
    dialog.querySelector("[data-reader-prev]").setAttribute("aria-keyshortcuts", "ArrowLeft");
    dialog.querySelector("[data-reader-next]").setAttribute("aria-keyshortcuts", "ArrowRight");
    dialog.addEventListener("keydown", event => {
      if (event.target.matches("textarea") || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
          !window.getSelection()?.isCollapsed) return;
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      const next = index + (event.key === "ArrowLeft" ? -1 : 1);
      if (links[next]) { event.preventDefault(); read(next); }
    });
    dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => {
      request?.abort();
      document.documentElement.classList.remove("source-reader-open");
      if (origin?.isConnected) origin.focus({preventScroll: true});
    });
  }

  async function copyCitation() {
    const field = dialog.querySelector("[data-reader-manual-copy]");
    const status = dialog.querySelector("[data-reader-copy-status]");
    const current = request;
    if (!field.value) return;
    try {
      await navigator.clipboard.writeText(field.value);
      if (!current.signal.aborted) status.textContent = t("Citation copied.", "Citation copiée.", "Cita copiada.");
    } catch {
      if (current.signal.aborted) return;
      field.hidden = false;
      field.focus();
      field.select();
      status.textContent = t("Citation selected. Use your device’s Copy command.",
        "Citation sélectionnée. Utilisez la commande Copier de votre appareil.",
        "Cita seleccionada. Usa la opción Copiar de tu dispositivo.");
    }
  }

  function showRelatedFlags(page, url) {
    const panel = dialog.querySelector(".reader-flags");
    const list = panel.querySelector("ul");
    for (const row of page.querySelectorAll("[data-document-flags] a[data-document-flag]")) {
      const dest = boardLink(row.dataset.documentFlag);
      if (!dest || !row.hasAttribute("href") || new URL(row.getAttribute("href"), url).href !== dest.href) continue;
      const label = row.querySelector("[data-finding-label]");
      if (!label) continue;
      const link = document.createElement("a");
      const title = label.textContent.trim();
      const lang = document.documentElement.lang;
      const translated = label.dataset[lang] || label.querySelector("[data-" + lang + "]")?.dataset[lang];
      const subject = row.querySelector("[data-finding-subject]")?.textContent.trim();
      link.textContent = "#" + row.dataset.documentFlag + " · " +
        (translated || window.ParticularsText?.(title) || title) + (subject ? " · " + subject : "");
      link.href = dest.href;
      link.className = "text-link";
      link.addEventListener("click", event => {
        if (!event.button && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
          origin = null;
          dialog.close();
        }
      });
      const li = document.createElement("li");
      li.append(link);
      list.append(li);
    }
    if (list.childElementCount) {
      panel.hidden = false;
      panel.querySelector("summary").textContent = t("Related flags", "Signalements associés", "Alertas relacionadas") + " (" + list.childElementCount + ")";
    }
  }

  async function read(position) {
    if (!links[position]) return;
    request?.abort();
    const controller = request = new AbortController();
    index = position;
    const link = links[index], url = new URL(link.href);
    const get = key => dialog.querySelector("[data-reader-" + key + "]");
    get("count").textContent = t("Source " + (index + 1) + " of " + links.length, "Source " + (index + 1) + " sur " + links.length, "Fuente " + (index + 1) + " de " + links.length);
    const flagId = origin?.closest('details[id^="flag-"]')?.id.slice(5);
    get("close").textContent = validId(flagId)
      ? t("Back to flag #" + flagId, "Retour au signalement nº " + flagId, "Volver a la alerta n.º " + flagId) : t("Close", "Fermer", "Cerrar");
    get("prev").textContent = t("← Previous", "← Précédente", "← Anterior");
    get("next").textContent = t("Next →", "Suivante →", "Siguiente →");
    get("prev").title = t("Previous source (left arrow)", "Source précédente (flèche gauche)", "Fuente anterior (flecha izquierda)");
    get("next").title = t("Next source (right arrow)", "Source suivante (flèche droite)", "Fuente siguiente (flecha derecha)");
    get("copy").hidden = true;
    get("copy").textContent = t("Copy citation", "Copier la citation", "Copiar cita");
    get("copy-status").textContent = "";
    const manual = get("manual-copy");
    manual.value = "";
    manual.hidden = true;
    manual.setAttribute("aria-label", t("Citation to copy", "Citation à copier", "Cita para copiar"));
    get("prev").disabled = index === 0;
    get("next").disabled = index === links.length - 1;
    get("full").href = url.href;
    get("full").textContent = t("Full document ↗", "Document complet ↗", "Documento completo ↗");
    get("full").setAttribute("aria-label", t("Open full document in a new tab", "Ouvrir le document complet dans un nouvel onglet", "Abrir el documento completo en otra pestaña"));
    get("title").textContent = link.textContent.trim();
    const quote = link.parentElement.querySelector("blockquote");
    get("quote").hidden = !quote;
    get("quote").textContent = quote?.textContent.trim() || "";
    const related = dialog.querySelector(".reader-flags");
    related.hidden = true;
    related.open = false;
    related.querySelector("ul").replaceChildren();
    const content = get("content"), label = get("label");
    const scroller = dialog.querySelector(".reader-scroll");
    scroller.scrollTop = 0;
    content.replaceChildren();
    label.textContent = t("Loading original source…", "Chargement du document original…", "Cargando la fuente original…");
    try {
      const sourceURL = new URL(url);
      sourceURL.searchParams.delete("fromFlag");
      const response = await fetch(sourceURL, {signal: controller.signal, headers: {Accept: "text/html"}});
      if (!response.ok) throw Error();
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      if (controller.signal.aborted) return;
      const title = page.querySelector(".doc-title");
      if (!title) throw Error();
      get("title").textContent = title.textContent.trim();
      showRelatedFlags(page, response.url || sourceURL);
      const hit = page.getElementById(url.hash.slice(1));
      const section = hit?.closest(".source-page") || page.querySelector(".source-page");
      const original = section?.querySelector("pre.page");
      if (!original) {
        label.textContent = page.querySelector(".notice") ? t("Only document metadata is available.", "Seules les métadonnées du document sont disponibles.", "Solo están disponibles los metadatos del documento.")
          : t("This file has no readable text.", "Ce fichier ne contient aucun texte lisible.", "Este archivo no contiene texto legible.");
        return;
      }
      const pageNumber = section.id.replace("source-page-", "");
      label.textContent = t("Original source · page ", "Document original · page ", "Fuente original · página ") + pageNumber;
      // Keep only the selected highlight. Never import markup from a source document.
      for (const child of original.childNodes) {
        if (child === hit && child.nodeName === "MARK") {
          const mark = document.createElement("mark");
          mark.textContent = child.textContent;
          content.append(mark);
        } else content.append(document.createTextNode(child.textContent));
      }
      const mark = content.querySelector("mark");
      if (mark) {
        manual.value = get("title").textContent + " · " + t("p. ", "p. ", "pág. ") + pageNumber + "\n" + mark.textContent;
        get("copy").hidden = false;
        scroller.scrollTop += Math.max(0, mark.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 72);
      }
    } catch {
      if (!controller.signal.aborted) label.textContent = t("Couldn’t load the preview. Open the full document or try this citation again.", "Impossible de charger l’aperçu. Ouvrez le document complet ou réessayez cette citation.", "No se pudo cargar la vista previa. Abre el documento completo o vuelve a seleccionar la cita.");
    }
  }

  document.addEventListener("click", event => {
    if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = event.target.closest("a[href]");
    if (!link || link.target || link.hasAttribute("download")) return;
    const group = sourceGroup(link);
    if (!group) return;
    const distinct = new Map();
    for (const item of group.querySelectorAll("a[href]")) if (sourceGroup(item) === group) distinct.set(item.href, item);
    links = [...distinct.values()];
    const position = links.findIndex(item => item.href === link.href);
    if (position < 0) return;
    event.preventDefault();
    if (!dialog) createReader();
    origin = link;
    dialog.showModal();
    document.documentElement.classList.add("source-reader-open");
    read(position);
  });
  window.addEventListener("popstate", () => { if (dialog?.open) dialog.close(); });
})();

// A tour visits real records in this workspace. It never submits a review decision.
(() => {
  const $ = sel => document.querySelector(sel);
  const t = (en, fr, es) => ({en, fr, es})[document.documentElement.lang] ?? en;
  const key = "particulars.tour.route";
  let steps = [], step = 0, panel, target, pending, trigger;
  const copy = {
    overview: [["Start with your parts", "Commencez par vos pièces", "Empieza por las piezas"], ["Each material is a part or ingredient in the finished product. The dashboard counts those materials, their documents and the findings waiting for review.", "Chaque matière est une pièce ou un ingrédient du produit fini. Le tableau de bord compte les matières, leurs documents et les signalements à vérifier.", "Cada material es una pieza o un ingrediente del producto terminado. El panel muestra cuántos materiales y documentos hay y cuántos hallazgos esperan revisión."]],
    country: [["Which origins have proof?", "Quelles origines sont documentées?", "¿Qué países de origen tienen respaldo?"], ["Open a country row to see its materials. Switch to documented origins to see which ones have a supporting source. A supplier’s address alone isn’t proof.", "Ouvrez un pays pour voir ses matières. Affichez les origines documentées pour trouver celles qui ont un justificatif. L’adresse du fournisseur ne suffit pas.", "Abre la fila de un país para ver sus materiales. Selecciona los orígenes documentados para ver cuáles cuentan con respaldo. La dirección del proveedor por sí sola no acredita el origen."]],
    material: [["Read the evidence for one material", "Consultez les preuves d’une matière", "Consulta la evidencia de un material"], ["Try “Where does this material come from?” Open a cited source to read the original. If there are several, use Next to compare them, then Close to come back here.", "Essayez « D’où vient cette matière? ». Ouvrez une source citée pour lire l’original. S’il y en a plusieurs, utilisez Suivante pour les comparer, puis Fermer pour revenir ici.", "Prueba con «¿De dónde proviene este material?». Abre una fuente citada para leer el original. Si hay varias fuentes, usa Siguiente para compararlas y Cerrar para volver aquí."]],
    flags: [["Make a review decision", "Prenez une décision", "Decide qué hacer con una alerta"], ["Read the finding and its sources. Choose Confirm issue if it needs follow-up, or Dismiss flag if it doesn’t apply. Once a confirmed issue is corrected, choose Mark fixed.", "Lisez le signalement et ses sources. Choisissez Confirmer le problème pour en assurer le suivi ou Écarter le signalement s’il ne s’applique pas. Une fois corrigé, choisissez Marquer comme corrigé.", "Lee el hallazgo y sus fuentes. Confirma el problema si requiere seguimiento o descarta la alerta si no corresponde. Cuando se corrija un problema confirmado, márcalo como corregido."]]
  };
  const routeKey = url => url.pathname.replace(/\/$/, "") + url.search;
  const plainURL = () => location.pathname + location.search;
  function makePlan() {
    const route = plainURL();
    const plan = [{kind: "overview", route}];
    if ($("#country-breakdown")) plan.push({kind: "country", route});
    const material = $('.material-row[data-status="conflict"] a[href*="input/"]')
      || $('.material-row a[href*="input/"]');
    if (material) plan.push({kind: "material", route: material.pathname + material.search});
    const flags = $('.metric-card[href*="flags"]');
    if (flags) plan.push({kind: "flags", route: flags.pathname + flags.search});
    return plan;
  }
  function clearTarget() { target?.classList.remove("tour-target"); target = null; }
  function finish(focus = true) {
    clearTarget();
    pending = null;
    steps = [];
    panel?.remove();
    panel = null;
    document.documentElement.style.removeProperty("--tour-space");
    try { sessionStorage.removeItem(key); } catch {}
    if (focus) (trigger?.isConnected ? trigger : $("#main"))?.focus({preventScroll: true});
  }
  function setupPanel() {
    if (panel) return;
    panel = document.createElement("aside");
    panel.className = "workspace-tour";
    panel.setAttribute("role", "region");
    panel.setAttribute("aria-labelledby", "tour-heading");
    panel.dataset.verbatim = "";
    panel.innerHTML = `<div class="tour-top"><span class="review-kicker" data-tour-count></span><button type="button" class="text-link" data-tour-exit></button></div>
      <h2 id="tour-heading" tabindex="-1"></h2><p data-tour-copy></p>
      <div class="tour-bottom"><div class="tour-progress" aria-hidden="true"></div><button type="button" class="button ghost" data-tour-back></button><button type="button" class="button primary" data-tour-next></button></div>`;
    document.body.append(panel);
    panel.querySelector("[data-tour-exit]").onclick = () => finish();
    panel.querySelector("[data-tour-back]").onclick = () => go(step - 1);
    panel.querySelector("[data-tour-next]").onclick = () => step === steps.length - 1 ? finish() : go(step + 1);
  }
  function show(scroll = true) {
    const current = steps[step];
    if (!current) return;
    setupPanel();
    clearTarget();
    let words = copy[current.kind];
    if (current.kind === "overview") target = $(".metric-strip");
    if (current.kind === "country") target = $(".country-heading") || $("#country-breakdown");
    if (current.kind === "material") target = $("#evidence-assistant") || $("#main .page-heading");
    if (current.kind === "flags") {
      const material = steps.find(s => s.kind === "material");
      const related = [...document.querySelectorAll('details[id^="flag-"]:not([hidden]) a[href$="#compare-sources"]')]
        .find(link => link.pathname + link.search === material?.route);
      const row = related?.closest("details") || $('[data-flag-board] details[open]:not([hidden])') || $(".index-row[id^=flag-]:not([hidden])");
      if (row) {
        row.open = true;
        target = row.querySelector("[data-flag-actions]") || row;
      } else {
        target = $(".filter-tabs");
        words = [[ "Your review queue", "Votre liste de vérification", "Tu lista de revisión"], ["There are no open findings here. Use All to revisit earlier decisions. New findings appear here when evidence needs attention.", "Il n’y a aucun signalement ouvert ici. Sélectionnez Tous pour revoir les décisions antérieures. Les nouveaux signalements apparaissent ici lorsqu’une preuve nécessite une vérification.", "No hay hallazgos abiertos aquí. Abre la pestaña de todas las alertas para consultar decisiones anteriores. Los nuevos hallazgos aparecen aquí cuando hay evidencia que revisar."]];
      }
    }
    const heading = panel.querySelector("h2");
    const count = panel.querySelector("[data-tour-count]");
    count.textContent = t("Workspace tour · ", "Visite guidée · ", "Recorrido · ") + (step + 1) + " / " + steps.length;
    heading.textContent = t(...words[0]);
    heading.setAttribute("aria-describedby", "tour-description");
    const description = panel.querySelector("[data-tour-copy]");
    description.id = "tour-description";
    description.textContent = t(...words[1]);
    panel.querySelector("[data-tour-exit]").textContent = t("Exit tour", "Quitter la visite", "Salir del recorrido");
    const back = panel.querySelector("[data-tour-back]");
    back.textContent = t("Back", "Retour", "Atrás");
    back.hidden = step === 0;
    panel.querySelector("[data-tour-next]").textContent = step === steps.length - 1 ? t("Finish", "Terminer", "Finalizar") : t("Next →", "Suivant →", "Siguiente →");
    panel.querySelector("[data-tour-next]").disabled = false;
    panel.querySelector(".tour-progress").replaceChildren(...steps.map((_, i) => {
      const bar = document.createElement("i"); bar.classList.toggle("filled", i <= step); return bar;
    }));
    target?.classList.add("tour-target");
    document.documentElement.style.setProperty("--tour-space", (panel.offsetHeight + 24) + "px");
    if (scroll) {
      heading.focus({preventScroll: true});
      const rect = target?.getBoundingClientRect();
      const header = $(".topbar")?.getBoundingClientRect().height || 0;
      if (rect) window.scrollBy({top: rect.top - header - 22, behavior: "instant"});
    }
  }
  function go(i) {
    if (!steps[i]) return;
    step = i;
    const dest = new URL(steps[i].route, location.origin);
    if (routeKey(dest) === routeKey(location)) { show(); return; }
    dest.hash = "tour-step-" + i;
    pending = dest.href;
    try { sessionStorage.setItem(key, JSON.stringify({destination: pending, steps})); } catch {}
    panel.querySelector("[data-tour-next]").disabled = true;
    const a = document.createElement("a");
    a.href = dest.href;
    a.hidden = true;
    panel.append(a); a.click(); a.remove();
  }
  function start(button) {
    if (!$(".metric-strip")) return;
    finish(false);
    trigger = button;
    steps = makePlan();
    step = 0;
    show();
  }
  function arrived() {
    // Snapshots saved by an earlier reader already have a dashboard and material links.
    const actions = $(".dashboard .page-heading .actions");
    if (actions && !$("[data-start-tour]")) {
      const restart = document.createElement("button");
      restart.type = "button";
      restart.className = "button ghost";
      restart.dataset.startTour = "";
      restart.dataset.fr = "Visite guidée";
      restart.dataset.en = "Workspace tour";
      restart.dataset.es = "Recorrido del espacio de trabajo";
      restart.textContent = t(restart.dataset.en, restart.dataset.fr, restart.dataset.es);
      actions.prepend(restart);
    }
    if (location.hash === "#tour" && $(".metric-strip")) {
      history.replaceState(history.state, "", plainURL());
      start($("[data-start-tour]"));
    } else if (/^#tour-step-\d+$/.test(location.hash)) {
      if (location.href !== pending) {
        let saved;
        try { saved = JSON.parse(sessionStorage.getItem(key)); } catch {}
        if (saved?.destination !== location.href || !Array.isArray(saved.steps) ||
            !saved.steps.every(s => Object.hasOwn(copy, s.kind) && typeof s.route === "string" && s.route.startsWith("/") && !s.route.startsWith("//"))) return finish(false);
        steps = saved.steps;
      }
      step = Number(location.hash.slice(11));
      pending = null;
      history.replaceState(history.state, "", plainURL());
      show();
    } else if (steps.length) finish(false);
  }
  document.addEventListener("click", event => {
    const startButton = event.target.closest("[data-start-tour]");
    if (startButton) start(startButton);
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && panel && !document.querySelector("dialog[open]")) { event.preventDefault(); finish(); }
  });
  window.addEventListener("particulars:preferences", () => { if (panel && !pending) show(false); });
  window.addEventListener("particulars:navigate", () => requestAnimationFrame(arrived));
  window.addEventListener("popstate", () => { if (panel) finish(false); });
  // Run after navigation.js has installed its history and focus handlers.
  requestAnimationFrame(arrived);
})();
