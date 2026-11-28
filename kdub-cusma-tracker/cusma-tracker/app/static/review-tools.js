/* Read citations beside the finding that led to them. Source content is copied as text. */
(() => {
  const t = (en, fr) => document.documentElement.lang === "fr" ? fr : en;
  let dialog, links, index, origin, request;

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
      <div class="reader-scroll" tabindex="0"><div class="reading-label" data-reader-label role="status"></div><pre data-reader-content></pre></div>
      <footer class="reader-foot"><div class="reader-arrows"><button type="button" class="button ghost" data-reader-prev></button>
        <button type="button" class="button ghost" data-reader-next></button></div>
        <a class="text-link" data-reader-full target="_blank" rel="noopener"></a></footer></div>`;
    document.body.append(dialog);
    dialog.querySelector("[data-reader-close]").onclick = () => dialog.close();
    dialog.querySelector("[data-reader-prev]").onclick = () => read(index - 1);
    dialog.querySelector("[data-reader-next]").onclick = () => read(index + 1);
    dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => {
      request?.abort();
      document.documentElement.classList.remove("source-reader-open");
      if (origin?.isConnected) origin.focus({preventScroll: true});
    });
  }

  async function read(position) {
    if (!links[position]) return;
    request?.abort();
    const controller = request = new AbortController();
    index = position;
    const link = links[index], url = new URL(link.href);
    const get = key => dialog.querySelector("[data-reader-" + key + "]");
    get("count").textContent = t("Source " + (index + 1) + " of " + links.length, "Source " + (index + 1) + " sur " + links.length);
    get("close").textContent = t("Close", "Fermer");
    get("prev").textContent = t("← Previous", "← Précédente");
    get("next").textContent = t("Next →", "Suivante →");
    get("prev").disabled = index === 0;
    get("next").disabled = index === links.length - 1;
    get("full").href = url.href;
    get("full").textContent = t("Full document ↗", "Document complet ↗");
    get("full").setAttribute("aria-label", t("Open full document in a new tab", "Ouvrir le document complet dans un nouvel onglet"));
    get("title").textContent = link.textContent.trim();
    const quote = link.parentElement.querySelector("blockquote");
    get("quote").hidden = !quote;
    get("quote").textContent = quote?.textContent.trim() || "";
    const content = get("content"), label = get("label");
    const scroller = dialog.querySelector(".reader-scroll");
    scroller.scrollTop = 0;
    content.replaceChildren();
    label.textContent = t("Loading original source…", "Chargement du document original…");
    try {
      const response = await fetch(url, {signal: controller.signal, headers: {Accept: "text/html"}});
      if (!response.ok) throw Error();
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      if (controller.signal.aborted) return;
      const title = page.querySelector(".doc-title");
      if (!title) throw Error();
      get("title").textContent = title.textContent.trim();
      const hit = page.getElementById(url.hash.slice(1));
      const section = hit?.closest(".source-page") || page.querySelector(".source-page");
      const original = section?.querySelector("pre.page");
      if (!original) {
        label.textContent = page.querySelector(".notice") ? t("Only document metadata is available.", "Seules les métadonnées du document sont disponibles.")
          : t("This file has no readable text.", "Ce fichier ne contient aucun texte lisible.");
        return;
      }
      const pageNumber = section.id.replace("source-page-", "");
      label.textContent = t("Original source · page ", "Document original · page ") + pageNumber;
      // Keep only the selected highlight. Never import markup from a source document.
      for (const child of original.childNodes) {
        if (child === hit && child.nodeName === "MARK") {
          const mark = document.createElement("mark");
          mark.textContent = child.textContent;
          content.append(mark);
        } else content.append(document.createTextNode(child.textContent));
      }
      const mark = content.querySelector("mark");
      if (mark) scroller.scrollTop += Math.max(0, mark.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 72);
    } catch {
      if (!controller.signal.aborted) label.textContent = t("Couldn’t load the preview. Open the full document or try this citation again.", "Impossible de charger l’aperçu. Ouvrez le document complet ou réessayez cette citation.");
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
  const t = (en, fr) => document.documentElement.lang === "fr" ? fr : en;
  const key = "particulars.tour.route";
  let steps = [], step = 0, panel, target, pending, trigger, returningFlag;
  const copy = {
    overview: [["Start with your parts", "Commencez par vos pièces"], ["Each material is a part or ingredient in the finished product. The dashboard counts those materials, their documents and the findings waiting for review.", "Chaque matière est une pièce ou un ingrédient du produit fini. Le tableau de bord compte les matières, leurs documents et les signalements à vérifier."]],
    country: [["Which origins have proof?", "Quelles origines sont documentées?"], ["Open a country row to see its materials. Switch to documented origins to see which ones have a supporting source. A supplier’s address alone isn’t proof.", "Ouvrez un pays pour voir ses matières. Affichez les origines documentées pour trouver celles qui ont un justificatif. L’adresse du fournisseur ne suffit pas."]],
    material: [["Read the evidence for one material", "Consultez les preuves d’une matière"], ["Try “Where does this material come from?” Open a cited source to read the original. If there are several, use Next to compare them, then Close to come back here.", "Essayez « D’où vient cette matière? ». Ouvrez une source citée pour lire l’original. S’il y en a plusieurs, utilisez Suivante pour les comparer, puis Fermer pour revenir ici."]],
    flags: [["Make a review decision", "Prenez une décision"], ["Read the finding and its sources. Choose Confirm issue if it needs follow-up, or Dismiss flag if it doesn’t apply. Once a confirmed issue is corrected, choose Mark fixed.", "Lisez le signalement et ses sources. Choisissez Confirmer le problème pour en assurer le suivi ou Écarter le signalement s’il ne s’applique pas. Une fois corrigé, choisissez Marquer comme corrigé."]]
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
        words = [[ "Your review queue", "Votre liste de vérification" ], ["There are no open findings here. Use All to revisit earlier decisions. New findings appear here when evidence needs attention.", "Il n’y a aucun signalement ouvert ici. Sélectionnez Tous pour revoir les décisions antérieures. Les nouveaux signalements apparaissent ici lorsqu’une preuve nécessite une vérification."]];
      }
    }
    const heading = panel.querySelector("h2");
    const count = panel.querySelector("[data-tour-count]");
    count.textContent = t("Workspace tour · ", "Visite guidée · ") + (step + 1) + " / " + steps.length;
    heading.textContent = t(...words[0]);
    heading.setAttribute("aria-describedby", "tour-description");
    const description = panel.querySelector("[data-tour-copy]");
    description.id = "tour-description";
    description.textContent = t(...words[1]);
    panel.querySelector("[data-tour-exit]").textContent = t("Exit tour", "Quitter la visite");
    const back = panel.querySelector("[data-tour-back]");
    back.textContent = t("Back", "Retour");
    back.hidden = step === 0;
    panel.querySelector("[data-tour-next]").textContent = step === steps.length - 1 ? t("Finish", "Terminer") : t("Next →", "Suivant →");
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
      restart.textContent = t(restart.dataset.en, restart.dataset.fr);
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
  function showReturnLink() {
    const section = $("#compare-sources");
    if (!section || !returningFlag || returningFlag.material !== plainURL() || section.querySelector("[data-return-flag]")) return;
    const a = document.createElement("a");
    a.className = "text-link return-flag";
    a.dataset.returnFlag = "";
    a.href = returningFlag.href;
    a.setAttribute("data-en", "← Back to this flag");
    a.setAttribute("data-fr", "← Retour au signalement");
    a.textContent = t("← Back to this flag", "← Retour au signalement");
    section.append(a);
  }
  document.addEventListener("click", event => {
    const startButton = event.target.closest("[data-start-tour]");
    if (startButton) start(startButton);
    const compare = event.target.closest('details[id^="flag-"] a[href$="#compare-sources"]');
    if (compare && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      returningFlag = {material: compare.pathname + compare.search, href: plainURL() + "#" + compare.closest("details").id};
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && panel && !document.querySelector("dialog[open]")) { event.preventDefault(); finish(); }
  });
  window.addEventListener("particulars:preferences", () => { if (panel && !pending) show(false); });
  window.addEventListener("particulars:navigate", () => { showReturnLink(); requestAnimationFrame(arrived); });
  window.addEventListener("popstate", () => { if (panel) finish(false); });
  // Run after navigation.js has installed its history and focus handlers.
  requestAnimationFrame(arrived);
})();
