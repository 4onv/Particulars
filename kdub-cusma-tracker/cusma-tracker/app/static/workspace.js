/* Rendering, navigation and review forms also work with JavaScript disabled. */
(() => {
  const root = document.documentElement;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

  const overview = root.dataset.view === "overview";
  const script = new URL(document.currentScript.src);
  const siteBase = new URL("../", script);
  const navigation = performance.getEntriesByType("navigation")[0]?.type;
  const internalVisit = document.referrer.startsWith(siteBase.href);
  const arriving = navigation === "reload" || (!internalVisit && navigation !== "back_forward");
  const autoPlay = overview && root.hasAttribute("data-show-intro") && arriving && !location.hash && !reducedMotion.matches
    && typeof HTMLDialogElement !== "undefined" && typeof HTMLDialogElement.prototype.showModal === "function";
  if (autoPlay) root.classList.add("intro-pending");

  function addRevisionLink() {
    const path = location.pathname.slice(siteBase.pathname.length);
    const saved = /^device-workspace\/([0-9a-f-]{36})\/$/.exec(path);
    const slot = saved?.[1] || (path === "workspaces/rivage/" ? "rivage" : "");
    const actions = document.querySelector(".dashboard .page-heading .actions");
    if (!slot || !actions || actions.querySelector("[data-compare-revision]")) return;
    const link = document.createElement("a");
    link.className = "button ghost";
    link.rel = "external";
    link.dataset.compareRevision = "";
    link.href = new URL("#compare-" + slot, siteBase);
    link.dataset.fr = "Comparer un ZIP mis à jour";
    link.dataset.es = "Comparar ZIP actualizado";
    link.dataset.en = "Compare replacement ZIP";
    link.textContent = link.dataset[root.lang] || link.dataset.en;
    actions.append(link);
  }
  window.addEventListener("particulars:navigate", addRevisionLink);

  document.addEventListener("DOMContentLoaded", () => {
    addRevisionLink();
    const intro = document.getElementById("intro");
    if (intro && autoPlay) {
      const stage = intro.querySelector(".phone-stage");
      const introName = intro.querySelector(".intro-name");
      const preview = stage.querySelector("[data-phone-preview]").content.firstElementChild;
      const films = stage.querySelector("[data-phone-turn]").content;
      const skip = intro.querySelector("[data-close-intro]");
      const request = new AbortController();
      const entered = performance.now();
      let frame;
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
        cancelAnimationFrame(frame);
        request.abort();
        stage.querySelector("canvas")?.remove();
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
      scheduleExit(6600);
      async function playFilm() {
        // Some older browsers can display still AVIF images but cannot play a sequence.
        const avif = await window.ImageDecoder?.isTypeSupported("image/avif").catch(() => false);
        for (const format of avif ? ["avif", "webp"] : ["webp"]) {
          if (!intro.open || closing) return;
          try {
            const source = films.querySelector(`[data-format="${format}"]`);
            const response = await fetch(source.getAttribute("src"), {signal: request.signal});
            if (!response.ok) continue;
            const film = await response.blob();
            await Promise.all(introName.getAnimations().map(effect => effect.finished));
            if (!intro.open || closing) return;
            objectURL = URL.createObjectURL(film);
            const phone = new Image();
            phone.alt = "";
            await new Promise((resolve, reject) => {
              phone.onload = resolve;
              phone.onerror = reject;
              phone.src = objectURL;
            });
            if (!intro.open || closing) return;
            poster.replaceWith(phone);
            scheduleExit(Math.min(3850, Math.max(0, 6600 - (performance.now() - entered))));
            return;
          } catch {
            if (objectURL) URL.revokeObjectURL(objectURL);
            objectURL = null;
          }
        }
        if (intro.open && !closing) scheduleExit(Math.max(0, 3500 - (performance.now() - entered)));
      }
      async function playTurn() {
        const canvas = document.createElement("canvas");
        canvas.setAttribute("aria-hidden", "true");
        stage.append(canvas);
        const restoreFilm = () => {
          stage.classList.remove("live");
          canvas.remove();
          if (intro.open && !closing) playFilm();
        };
        try {
          const [module] = await Promise.all([
            import(new URL("phone-studio.js", script).href),
            new Promise(resolve => setTimeout(resolve, 340))
          ]);
          if (!intro.open || closing) return;
          const draw = await module.createPhone(canvas, new URL("images/iphone-17-pro-max.glb", script), request.signal);
          if (!intro.open || closing) return;
          if (!draw(0)) { restoreFilm(); return; }
          stage.classList.add("live");
          // Give the opening lighting cue time to travel before the chassis moves.
          const start = Math.max(entered + 1420, performance.now() + 100);
          const duration = 3250;
          // A late GPU initialization still gets a complete turn. A background tab
          // can suspend animation frames, so keep a separate deadline for dismissal.
          scheduleExit(start + duration + 1100 - performance.now());
          function turn(now) {
            if (closing || !intro.open) return;
            const progress = Math.min(1, Math.max(0, (now - start) / duration));
            if (!draw(progress)) { restoreFilm(); return; }
            if (progress < 1) frame = requestAnimationFrame(turn);
            else scheduleExit(320);
          }
          frame = requestAnimationFrame(turn);
        } catch {
          restoreFilm();
        }
      }
      if (navigator.connection?.saveData || navigator.onLine === false) scheduleExit(3350);
      else playTurn();
    }
    root.classList.remove("intro-pending");

  });

})();
