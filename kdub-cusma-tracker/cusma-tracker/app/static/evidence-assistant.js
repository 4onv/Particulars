/* Each question belongs to one material and review state, for this tab's session. */
(() => {
  const questions = new Map();
  let active;

  function showAnswer(announce = false) {
    if (!active) return;
    const { root, state, context, input } = active;
    const language = document.documentElement.lang;
    const result = root.querySelector("[data-ask-result]");
    const status = root.querySelector("[data-ask-status]");
    const prompt = state.prompt && root.querySelector('[data-ask-prompt="' + state.prompt + '"]');
    const question = prompt ? prompt.textContent.trim() : state.question;
    if (state.draftMatchesPrompt && prompt) state.draft = question;
    if (input.value !== state.draft) input.value = state.draft;
    if (!question) return;

    let response;
    try {
      response = window.ParticularsEvidence.ask(question, context, language);
    } catch {
      response = {
        answer: window.ParticularsText("The assistant could not read this record. Open the evidence chain below."),
        citations: []
      };
    }
    root.querySelector("[data-ask-question-label]").textContent = question;
    root.querySelector("[data-ask-answer]").textContent = response.answer;
    const list = root.querySelector("[data-ask-source-list]");
    list.replaceChildren();
    for (const id of new Set(response.citations)) {
      const template = active.references.get(String(id));
      if (template) list.append(template.content.cloneNode(true));
    }
    root.querySelector("[data-ask-sources]").hidden = !list.childElementCount;
    result.hidden = false;
    if (announce || status.textContent) status.textContent = response.answer;
  }

  function ask(prompt) {
    const { root, state, input } = active;
    const question = (prompt?.textContent || input.value).trim();
    if (!question) {
      input.setCustomValidity(window.ParticularsText("Enter a question or choose one below."));
      input.reportValidity();
      input.focus();
      return;
    }
    input.setCustomValidity("");
    state.question = question;
    state.prompt = prompt?.dataset.askPrompt;
    state.draft = question;
    state.draftMatchesPrompt = Boolean(prompt);
    showAnswer(true);
    // Keep keyboard focus on the control that submitted the question.
    root.querySelector("[data-ask-result]").scrollIntoView({block: "nearest"});
  }

  function bind() {
    const root = document.querySelector("#evidence-assistant");
    if (!root) {
      active = null;
      return;
    }
    if (root === active?.root) return;
    const key = location.pathname + location.search;
    let state = questions.get(key);
    if (!state) {
      if (questions.size >= 20) questions.delete(questions.keys().next().value);
      state = {draft: "", question: ""};
      questions.set(key, state);
    }
    const context = JSON.parse(root.querySelector("[data-ask-context]").textContent);
    const references = new Map(Array.from(root.querySelectorAll("template[data-ask-reference]"),
      template => [template.dataset.askReference, template]));
    const input = root.querySelector("[data-ask-input]");
    active = {root, context, references, input, state};
    root.addEventListener("click", event => {
      const button = event.target.closest("[data-ask-submit], [data-ask-prompt]");
      if (button) ask(button.hasAttribute("data-ask-prompt") ? button : null);
    });
    input.addEventListener("keydown", event => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        ask(null);
      }
    });
    input.addEventListener("input", () => {
      input.setCustomValidity("");
      state.draft = input.value;
      state.draftMatchesPrompt = false;
    });
    showAnswer();
  }

  let language = document.documentElement.lang;
  window.addEventListener("particulars:preferences", () => {
    if (document.documentElement.lang === language) return;
    language = document.documentElement.lang;
    active?.input.setCustomValidity("");
    showAnswer();
  });
  window.addEventListener("particulars:navigate", bind);
  bind();
})();
