(() => {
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
