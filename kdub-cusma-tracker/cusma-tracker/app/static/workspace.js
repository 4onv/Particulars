/* Rendering, navigation and review forms also work with JavaScript disabled. */
(() => {
  const root = document.documentElement;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const seenKey = "particulars.intro.seen";
  root.classList.add("has-js");

  let seen = false;
  try { seen = sessionStorage.getItem(seenKey) === "1"; } catch { /* Storage is optional. */ }
  const overview = root.dataset.view === "overview";
  const autoPlay = overview && !location.hash && !seen &&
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
      buildPhoneCase(intro.querySelector(".phone-case"));
      playedManually = manual;
      try { sessionStorage.setItem(seenKey, "1"); } catch { /* Private browsing. */ }
      intro.showModal();
      root.classList.add("intro-active");
      intro.querySelector("[data-close-intro]").focus({preventScroll: true});
      // A timeout also releases the dialog if a stylesheet or animation fails to load.
      fallback = window.setTimeout(finish, reducedMotion.matches ? 2800 : 7200);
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

  // Extrude the rounded outline between the two faces. Each tangent surface
  // spans the full case depth, including when the handset is exactly edge-on.
  function buildPhoneCase(shell) {
    if (shell.childElementCount) return;
    const width = 100;
    const height = width * 903 / 440;
    const radius = 14.6;
    const corners = [
      [width - radius, radius], [width - radius, height - radius],
      [radius, height - radius], [radius, radius],
    ];
    const outline = [];
    for (const [corner, [cx, cy]] of corners.entries()) {
      for (let step = 0; step <= 8; step++) {
        const angle = (corner - 1 + step / 8) * Math.PI / 2;
        outline.push([cx + radius * Math.cos(angle), cy + radius * Math.sin(angle)]);
      }
    }
    const facets = document.createDocumentFragment();
    for (const [i, [x, y]] of outline.entries()) {
      const [nx, ny] = outline[(i + 1) % outline.length];
      const angle = Math.atan2(ny - y, nx - x);
      const facet = document.createElement("i");
      facet.style.left = ((nx + x) / 2) + "%";
      facet.style.top = ((ny + y) / (2 * height) * 100) + "%";
      facet.style.width = "calc(" + Math.hypot(nx - x, ny - y) + "% + .35px)";
      facet.style.setProperty("--tangent", angle + "rad");
      facet.style.setProperty("--reflection", (0.77 + 0.21 * Math.cos(angle - 0.65)).toFixed(3));
      facets.append(facet);
    }
    shell.append(facets);
  }
})();
