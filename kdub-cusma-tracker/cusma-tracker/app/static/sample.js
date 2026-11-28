/* Public sample only. A review reason belongs to this installation. */
const sampleBase = new URL("../", document.currentScript.src);
const {sampleState, sampleClaim} = document.documentElement.dataset;
const reviewKey = sampleBase.pathname + ":sample-review";
let savedReview;
try {
  const record = JSON.parse(window.localStorage.getItem(reviewKey));
  if (record?.claim_id === Number(sampleClaim)) savedReview = record;
} catch {
  // A fresh installation may have no available window.localStorage.
}

const nativeBridge = window.ReactNativeWebView;
if (nativeBridge) document.documentElement.dataset.expoView = "true";
if (!nativeBridge && "serviceWorker" in navigator) {
  navigator.serviceWorker.register(new URL("service-worker.js", sampleBase)).catch(() => {});
}

for (const form of document.querySelectorAll("[data-sample-review]")) {
  form.querySelector("fieldset").disabled = false;
  form.addEventListener("submit", event => {
    event.preventDefault();
    const {decision, reason} = form.elements;
    const explanation = reason.value.trim();
    const message = form.querySelector("[data-review-message]");
    if (!explanation) {
      message.textContent = "Enter a reason for this decision.";
      reason.focus();
      return;
    }
    const target = form.querySelector(`[data-review-target="${decision.value}"]`);
    if (!target) return;
    try {
      window.localStorage.setItem(reviewKey, JSON.stringify({
        claim_id: Number(sampleClaim), decision: decision.value,
        reason: explanation, recorded_at: new Date().toISOString(),
      }));
    } catch {
      message.textContent = "This browser could not save your decision. Check that local storage is available.";
      return;
    }
    location.assign(target.href);
  });
}

const resume = document.querySelector("[data-resume-review]");
if (resume && savedReview) {
  const link = Array.from(resume.querySelectorAll("a"))
    .find(item => item.dataset.decision === savedReview.decision);
  if (link) {
    resume.hidden = false;
    link.hidden = false;
  }
}

document.querySelector("[data-reset-review]")?.addEventListener("click", () => {
  try { window.localStorage.removeItem(reviewKey); } catch {}
});

const reason = document.querySelector("[data-review-reason]");
const review = savedReview?.decision === sampleState ? savedReview : null;
if (reason && review) {
  reason.textContent = "Reason: " + review.reason;
  reason.hidden = false;
}

for (const download of document.querySelectorAll("[data-dossier-format]")) {
  const format = download.dataset.dossierFormat;
  const includeReview = format === "json" && review;
  if (!nativeBridge && !includeReview) continue;
  download.addEventListener("click", async event => {
    event.preventDefault();
    const status = document.querySelector("[data-download-status]");
    status.textContent = "Preparing your dossier…";
    try {
      const response = await fetch(download.href);
      if (!response.ok) throw new Error("Dossier unavailable");
      let content = await response.text();
      if (includeReview) {
        const dossier = JSON.parse(content);
        dossier.sample_review = review;
        content = JSON.stringify(dossier, null, 2);
      }
      if (nativeBridge) {
        nativeBridge.postMessage(JSON.stringify({type: "share-dossier", format, content}));
      } else {
        const blob = new Blob([content], {type: "application/json"});
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "particulars-dossier.json";
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 60_000);
      }
      status.textContent = "";
    } catch {
      status.textContent = "The dossier could not be downloaded. Try again.";
    }
  });
}
