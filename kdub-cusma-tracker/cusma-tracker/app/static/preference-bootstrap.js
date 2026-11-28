(() => {
  let savedTheme, savedLanguage;
  try {
    savedTheme = localStorage.getItem("particulars.theme");
    savedLanguage = localStorage.getItem("particulars.language");
  } catch { /* Preferences also work for this session without storage. */ }
  const root = document.documentElement;
  root.classList.add("has-js");
  root.dataset.theme = ["dark", "light"].includes(savedTheme) ? savedTheme
    : matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const preferred = (navigator.languages || [navigator.language])
    .map(tag => tag.split("-")[0]).find(code => code === "en" || code === "fr");
  root.lang = ["en", "fr"].includes(savedLanguage) ? savedLanguage : (preferred || "en");
})();
