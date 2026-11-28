/* Rendering, navigation and review forms also work with JavaScript disabled. */
(() => {
  const root = document.documentElement;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const seenKey = "particulars.intro.seen";
  root.classList.add("has-js");

  let seen = false;
  try { seen = sessionStorage.getItem(seenKey) === "1"; } catch { /* Storage is optional. */ }
  const autoPlay = location.pathname === "/" && !location.hash && !seen &&
    !reducedMotion.matches && typeof HTMLDialogElement !== "undefined";
  if (autoPlay) root.classList.add("intro-pending");

  document.addEventListener("DOMContentLoaded", () => {
    const intro = document.getElementById("intro");
    const replay = document.querySelector("[data-replay-intro]");
    let fallback;
    let playedManually = false;

    function finish() {
      clearTimeout(fallback);
      if (intro?.open) intro.close();
      root.classList.remove("intro-pending", "intro-active");
    }

    function play(manual) {
      if (!intro || !intro.showModal || intro.open) return;
      playedManually = manual;
      try { sessionStorage.setItem(seenKey, "1"); } catch { /* Private browsing. */ }
      intro.showModal();
      root.classList.add("intro-active");
      intro.querySelector("[data-close-intro]").focus({preventScroll: true});
      // A timeout also releases the dialog if a stylesheet or animation fails to load.
      fallback = window.setTimeout(finish, reducedMotion.matches ? 2800 : 6100);
    }

    if (intro) {
      replay?.addEventListener("click", () => play(true));
      intro.querySelector("[data-close-intro]").addEventListener("click", finish);
      intro.addEventListener("animationend", event => {
        if (event.target === intro && event.animationName === "intro-finish") finish();
      });
      intro.addEventListener("close", () => {
        clearTimeout(fallback);
        root.classList.remove("intro-pending", "intro-active");
        (playedManually ? replay : document.getElementById("main"))?.focus({preventScroll: true});
      });
      reducedMotion.addEventListener("change", event => { if (event.matches) finish(); });
      if (autoPlay) play(false);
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
      if (location.pathname === "/") {
        const current = location.hash === "#materials" ? "/#materials" : "/";
        for (const link of document.querySelectorAll('.nav-link[href="/"], .nav-link[href="/#materials"]')) {
          const active = link.getAttribute("href") === current;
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
