/* Preferences belong to the reader. Evidence and form values keep their original text. */
(() => {
  const root = document.documentElement;
  const colorScheme = matchMedia("(prefers-color-scheme: dark)");
  const catalogs = {fr: window.ParticularsFrench, es: window.ParticularsSpanish};
  const originals = new WeakMap();
  const raw = "script, style, template, pre:not([data-fr]):not([data-es]), code, textarea, svg, [translate=no], [data-verbatim], [data-language-choice] option, .evi, .wordmark, .request-source, [data-review-reason]";
  const attributes = ["aria-label", "title", "placeholder", "alt"];
  let hasThemeChoice = false;
  try { hasThemeChoice = ["light", "dark"].includes(localStorage.getItem("particulars.theme")); } catch {}

  function localizedText(text) {
    const catalog = catalogs[root.lang];
    const trimmed = text.trim();
    if (!trimmed || !catalog) return text;
    const key = trimmed.replace(/\s+/g, " ");
    let translated = Object.hasOwn(catalog.exact, key) ? catalog.exact[key] : undefined;
    if (translated === undefined) {
      for (const [pattern, replacement] of catalog.patterns) {
        if (!pattern.test(key)) continue;
        translated = key.replace(pattern, replacement);
        break;
      }
    }
    return translated === undefined ? text : text.replace(trimmed, () => translated);
  }
  window.ParticularsText = localizedText;

  // Keep the English source on each translated node. If the app replaces its contents
  // (a validation error, count or route change), the new source supersedes the old one.
  function display(node, key, current, override, sourceLabel = false) {
    const old = originals.get(node)?.[key];
    const source = old && current === old.displayed ? old.source : current;
    const trimmed = source.trim();
    const catalog = catalogs[root.lang];
    if (sourceLabel && override == null && catalog) {
      const key = trimmed.replace(/\s+/g, " ");
      override = Object.hasOwn(catalog?.sourceLabels ?? {}, key) ? catalog.sourceLabels[key] : trimmed;
    }
    const shown = override != null ? source.replace(trimmed, () => override)
      : localizedText(source);
    if (shown !== current || old) {
      const values = originals.get(node) || {};
      values[key] = {source, displayed: shown};
      originals.set(node, values);
    }
    return shown;
  }

  function translateText(node) {
    if (!node.data.trim()) return;
    const parent = node.parentElement;
    const shown = display(node, "text", node.data, parent?.getAttribute("data-" + root.lang), parent?.hasAttribute("data-source-label"));
    if (shown !== node.data) node.data = shown;
  }

  function translateAttributes(element) {
    for (const name of attributes) {
      const current = element.getAttribute(name);
      if (!current) continue;
      const next = display(element, name, current, element.getAttribute("data-" + root.lang + "-" + name));
      if (current !== next) element.setAttribute(name, next);
    }
  }

  function localizePage() {
    const tree = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (node.nodeType === Node.ELEMENT_NODE && node.matches(raw)) {
          // A placeholder is UI copy even when the textarea contains a verbatim declaration.
          if (node.matches("textarea")) translateAttributes(node);
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    while (tree.nextNode()) {
      const node = tree.currentNode;
      if (node.nodeType === Node.TEXT_NODE) translateText(node);
      else translateAttributes(node);
    }
    const title = document.querySelector("title");
    const english = title.textContent;
    const suffix = " · Particulars";
    const original = originals.get(title)?.title;
    const source = original && original.displayed === english ? original.source : english;
    const localized = catalogs[root.lang] && source.endsWith(suffix)
      ? title.getAttribute("data-" + root.lang) ?? (localizedText(source.slice(0, -suffix.length)) + suffix) : source;
    originals.set(title, {title: {source, displayed: localized}});
    if (localized !== title.textContent) title.textContent = localized;
    for (const select of document.querySelectorAll("[data-language-choice]")) {
      // Snapshots saved by older releases keep their original header.
      if (!select.querySelector('option[value="es"]')) {
        const option = new Option("Español", "es");
        option.lang = "es";
        select.add(option);
      }
      select.value = root.lang;
    }
    syncTheme();
  }

  window.ParticularsSetText = (element, english) => {
    const shown = window.ParticularsText(english);
    element.textContent = shown;
    if (element.firstChild) originals.set(element.firstChild, {text: {source: english, displayed: shown}});
  };

  function syncTheme() {
    const dark = root.dataset.theme === "dark";
    for (const button of document.querySelectorAll("[data-theme-toggle]")) {
      button.setAttribute("aria-pressed", String(dark));
    }
    document.querySelector('meta[name="theme-color"]').content = dark ? "#181815" : "#f5f5ef";
  }

  function save(key, value) {
    try { localStorage.setItem("particulars." + key, value); } catch {}
  }
  function notify() {
    const detail = {language: root.lang, theme: root.dataset.theme};
    window.dispatchEvent(new CustomEvent("particulars:preferences", {detail}));
    window.ReactNativeWebView?.postMessage(JSON.stringify({type: "preferences", ...detail}));
  }
  function changeLanguage(language) {
    root.lang = language;
    localizePage();
    const filter = document.querySelector("[data-input-search]");
    if (filter?.value) filter.dispatchEvent(new Event("input"));
    notify();
  }
  document.addEventListener("change", event => {
    if (!event.target.matches("[data-language-choice]")) return;
    const language = event.target.value;
    if (!["en", "fr", "es"].includes(language)) return;
    save("language", language);
    changeLanguage(language);
  });
  document.addEventListener("click", event => {
    if (!event.target.closest("[data-theme-toggle]")) return;
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    hasThemeChoice = true;
    save("theme", root.dataset.theme);
    syncTheme();
    notify();
  });
  colorScheme.addEventListener("change", event => {
    if (!hasThemeChoice) {
      root.dataset.theme = event.matches ? "dark" : "light";
      syncTheme();
      notify();
    }
  });
  window.addEventListener("storage", event => {
    if (event.key === "particulars.language" && ["en", "fr", "es"].includes(event.newValue)) {
      changeLanguage(event.newValue);
    } else if (event.key === "particulars.theme" && ["light", "dark"].includes(event.newValue)) {
      root.dataset.theme = event.newValue;
      hasThemeChoice = true;
      syncTheme();
      notify();
    }
  });
  window.addEventListener("particulars:navigate", localizePage);
  const live = "[role=status], [role=alert], [aria-live]";
  new MutationObserver(records => {
    if (!catalogs[root.lang]) return;
    for (const record of records) {
      const element = record.target.nodeType === Node.TEXT_NODE ? record.target.parentElement : record.target;
      if (!element?.closest(live) || element.closest(raw)) continue;
      for (const node of element.childNodes) {
        if (node.nodeType === Node.TEXT_NODE) translateText(node);
      }
    }
  }).observe(document.body, {subtree: true, childList: true, characterData: true});
  localizePage();
  notify();
})();
