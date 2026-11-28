/* Rendering, navigation and review forms also work with JavaScript disabled. */
(() => {
  const root = document.documentElement;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  root.classList.add("has-js");

  const overview = root.dataset.view === "overview";
  const siteBase = new URL("../", document.currentScript.src);
  const navigation = performance.getEntriesByType("navigation")[0]?.type;
  const internalVisit = document.referrer.startsWith(siteBase.href);
  const arriving = navigation === "reload" || (!internalVisit && navigation !== "back_forward");
  const autoPlay = overview && arriving && !location.hash && !reducedMotion.matches
    && typeof HTMLDialogElement !== "undefined" && typeof HTMLDialogElement.prototype.showModal === "function";
  if (autoPlay) root.classList.add("intro-pending");

  document.addEventListener("DOMContentLoaded", () => {
    const intro = document.getElementById("intro");
    if (intro && autoPlay) {
      const stage = intro.querySelector(".phone-stage");
      const introName = intro.querySelector(".intro-name");
      const preview = stage.querySelector("[data-phone-preview]").content.firstElementChild;
      const animation = stage.querySelector("[data-phone-turn]").content.firstElementChild;
      const skip = intro.querySelector("[data-close-intro]");
      const request = new AbortController();
      const entered = performance.now();
      let objectURL;
      let timer;
      let closing = false;

      function finish() {
        if (intro.open) intro.close();
      }

      function fadeOut() {
        if (!intro.open || closing) return;
        closing = true;
        intro.classList.add("is-leaving");
        root.classList.add("workspace-arriving");
        // Let the opening wordmark become the brand at the actual navigation position.
        const title = introName.querySelector(".wordmark");
        const target = Array.from(document.querySelectorAll(".brand .wordmark, .mobile-brand .wordmark"))
          .find(wordmark => wordmark.getBoundingClientRect().width);
        const duration = parseFloat(getComputedStyle(intro).getPropertyValue("--handoff")) || 510;
        if (target && title.animate && !reducedMotion.matches) {
          const from = title.getBoundingClientRect();
          const to = target.getBoundingClientRect();
          const targetStyle = getComputedStyle(target);
          introName.classList.add("moving-brand");
          root.classList.add("brand-in-flight");
          title.animate([
            { transform: "none", color: getComputedStyle(title).color },
            { transform: `translate(${to.left - from.left}px, ${to.top - from.top}px) scale(${to.width / from.width}, ${to.height / from.height})`, color: targetStyle.color }
          ], { duration, easing: "cubic-bezier(.55,.05,.16,1)", fill: "forwards" });
          title.firstElementChild.animate([
            { color: getComputedStyle(title.firstElementChild).color },
            { color: getComputedStyle(target.firstElementChild).color }
          ], { duration, fill: "forwards" });
        }
        timer = window.setTimeout(finish, duration);
      }

      function scheduleExit(delay) {
        clearTimeout(timer);
        timer = window.setTimeout(fadeOut, delay);
      }

      skip.addEventListener("click", finish);
      intro.addEventListener("close", () => {
        clearTimeout(timer);
        request.abort();
        if (objectURL) URL.revokeObjectURL(objectURL);
        root.classList.remove("intro-pending", "intro-active", "brand-in-flight");
        document.getElementById("main")?.focus({preventScroll: true});
      });
      reducedMotion.addEventListener("change", event => { if (event.matches) finish(); });
      window.addEventListener("pagehide", finish, {once: true});
      intro.showModal();
      root.classList.add("intro-active");
      const poster = preview.cloneNode();
      stage.append(poster);
      // Keep the still on screen if the animation is slow to download.
      scheduleExit(7500);
      async function playTurn() {
        try {
          const response = await fetch(animation.getAttribute("src"), {signal: request.signal});
          if (!response.ok) throw new Error("The phone animation could not load.");
          const film = await response.blob();
          // Start the turn after the light, wordmark and still have appeared.
          await Promise.all(introName.getAnimations().map(effect => effect.finished));
          if (!intro.open || closing) return;
          objectURL = URL.createObjectURL(film);
          const phone = new Image();
          phone.alt = "";
          phone.onload = () => {
            if (!intro.open || closing) return;
            poster.replaceWith(phone);
            scheduleExit(3850);
          };
          phone.src = objectURL;
        } catch {
          if (intro.open && !closing) scheduleExit(Math.max(0, 3500 - (performance.now() - entered)));
        }
      }
      playTurn();
    }
    root.classList.remove("intro-pending");

    const search = document.querySelector("[data-input-search]");
    const filter = document.querySelector("[data-status-filter]");
    if (search && filter) {
      const rows = Array.from(document.querySelectorAll(".material-row"));
      const empty = document.querySelector("[data-no-matches]");
      const report = document.querySelector("[data-filter-result]");
      function updateRows() {
        const query = search.value.trim().toLocaleLowerCase();
        let visible = 0;
        for (const row of rows) {
          row.hidden = (filter.value !== "" && filter.value !== row.dataset.status) ||
            !row.querySelector("summary").textContent.toLocaleLowerCase().includes(query);
          if (!row.hidden) visible++;
        }
        empty.hidden = visible > 0 || rows.length === 0;
        report.textContent = visible + (visible === 1 ? " input shown" : " inputs shown");
      }
      search.addEventListener("input", updateRows);
      filter.addEventListener("change", updateRows);
      document.querySelector("[data-clear-filter]").addEventListener("click", () => {
        search.value = ""; filter.value = ""; updateRows(); search.focus();
      });
    }

    function syncAnchor() {
      const target = document.getElementById(location.hash.slice(1));
      if (target?.matches("details.index-row")) target.open = true;
      if (overview) {
        const current = location.hash === "#materials" ? "materials" : "overview";
        for (const link of document.querySelectorAll(".nav-link[data-section]")) {
          const active = link.dataset.section === current;
          link.classList.toggle("selected", active);
          if (active) link.setAttribute("aria-current", "page");
          else link.removeAttribute("aria-current");
        }
      }
    }
    const menu = document.querySelector(".mobile-menu");
    menu?.addEventListener("click", event => {
      if (event.target.closest("a")) menu.open = false;
    });
    syncAnchor();
    window.addEventListener("hashchange", syncAnchor);
  });

})();
