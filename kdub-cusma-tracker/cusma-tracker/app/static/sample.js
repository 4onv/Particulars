/* Native sharing also works against a user-configured private workspace.
   Review notes and offline storage below belong only to the public sample. */
(() => {
  const base = new URL("../", document.currentScript.src);
  const reviewKey = base.pathname + ":sample-review";
  const root = document.documentElement;
  const native = window.ReactNativeWebView;
  const offlineAvailable = Boolean(root.dataset.sampleState && !native && "serviceWorker" in navigator);
  async function offlineWorker(checkForUpdate = false) {
    const registration = await navigator.serviceWorker.register(new URL("service-worker.js", base), {updateViaCache: "none"});
    if (checkForUpdate && registration.active && navigator.onLine) registration.update().catch(() => {});
    if (registration.active) return registration.active;
    const worker = registration.installing || registration.waiting;
    if (!worker) throw new Error("Offline installation unavailable");
    return new Promise((resolve, reject) => {
      function check() {
        if (worker.state === "activated" || worker.state === "redundant") {
          worker.removeEventListener("statechange", check);
          if (worker.state === "activated") resolve(worker);
          else reject(new Error("Offline installation failed"));
        }
      }
      worker.addEventListener("statechange", check);
      check();
    });
  }

  function savedReview() {
    if (!root.dataset.sampleState) return null;
    try {
      const saved = JSON.parse(localStorage.getItem(reviewKey));
      if (saved?.claim_id === Number(root.dataset.sampleClaim)) return saved;
    } catch { /* Storage is optional. */ }
    return null;
  }
  function currentReview() {
    const saved = savedReview();
    return saved?.decision === root.dataset.sampleState ? saved : null;
  }

  function refresh() {
    if (native) root.dataset.expoView = "true";
    const note = document.querySelector("[data-review-reason]");
    if (note) {
      note.textContent = currentReview()?.reason || "";
      note.hidden = !note.textContent;
    }
    const panel = document.querySelector("[data-offline-panel]");
    if (panel) panel.hidden = !offlineAvailable;
    const resume = document.querySelector("[data-resume-review]");
    if (resume) {
      const saved = savedReview();
      let found = false;
      for (const link of resume.querySelectorAll("[data-resume-state]")) {
        link.hidden = link.dataset.resumeState !== saved?.decision;
        if (!link.hidden) found = true;
      }
      resume.hidden = !found;
    }
  }
  if (offlineAvailable) offlineWorker(true).catch(() => {});
  refresh();
  window.addEventListener("particulars:navigate", refresh);

  document.addEventListener("click", async event => {
    if (event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const link = event.target.closest("a");
    if (link?.dataset.reviewTarget && root.dataset.sampleState) {
      const decision = link.dataset.reviewTarget;
      const field = link.closest(".actions")?.previousElementSibling?.querySelector("[data-note-input]");
      try {
        if (decision === "proposed") localStorage.removeItem(reviewKey);
        else localStorage.setItem(reviewKey, JSON.stringify({
          claim_id: Number(root.dataset.sampleClaim), decision, reason: field?.value.trim() || "",
          recorded_at: new Date().toISOString()
        }));
      } catch { /* A regular decision still opens its sample outcome. */ }
    }

    const save = event.target.closest("[data-save-offline]");
    if (save && offlineAvailable) {
      save.disabled = true;
      const status = document.querySelector("[data-offline-status]");
      status.textContent = "Saving sample pages and dossiers…";
      try {
        const worker = await offlineWorker();
        const channel = new MessageChannel();
        const saved = new Promise(resolve => {
          channel.port1.onmessage = reply => { channel.port1.close(); resolve(reply.data); };
        });
        worker.postMessage("save-demo", [channel.port2]);
        if (!(await saved)) throw new Error("Incomplete download");
        status.textContent = "Sample saved for offline use.";
      } catch {
        status.textContent = "Could not finish saving. Reconnect and try again.";
        save.disabled = false;
      }
      return;
    }

    const format = link?.dataset.dossierFormat;
    const review = format === "json" ? currentReview() : null;
    const flags = window.ParticularsFlagReview;
    const reviewedFlags = flags?.hasDecisions();
    if (!format || (!native && !review?.reason && !reviewedFlags)) return;
    event.preventDefault();
    const status = document.querySelector("[data-download-status]");
    if (status) status.textContent = "Preparing your dossier…";
    try {
      const response = await fetch(link.href);
      if (!response.ok) throw new Error("Dossier unavailable");
      let content = await response.text();
      if (review || reviewedFlags) {
        let dossier;
        if (format === "json") dossier = JSON.parse(content);
        else {
          const json = await fetch(document.querySelector('[data-dossier-format="json"]').href);
          if (!json.ok) throw new Error("Dossier unavailable");
          dossier = await json.json();
        }
        if (review) dossier.sample_review = review;
        if (reviewedFlags) flags.applyToDossier(dossier);
        content = format === "json" ? JSON.stringify(dossier, null, 2) : flags.updateCsv(content, dossier.inputs);
      }
      if (native) native.postMessage(JSON.stringify({type: "share-dossier", format, content}));
      else {
        const blob = URL.createObjectURL(new Blob([content], {type: format === "json" ? "application/json" : "text/csv;charset=utf-8"}));
        const download = document.createElement("a");
        download.href = blob;
        download.download = "particulars-dossier." + format;
        document.body.append(download);
        download.click();
        download.remove();
        setTimeout(() => URL.revokeObjectURL(blob), 60000);
      }
      if (status) status.textContent = "";
    } catch {
      if (status) status.textContent = "The dossier could not be opened. Try again.";
    }
  }, true);
})();
