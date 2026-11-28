/* Run OCR inside the import worker. Only first-party static model files are requested. */
export async function transcribe(py, tasks, runtimeRoot, progress) {
  const results = [];
  if (!tasks.length) return results;
  const assets = new URL("ocr/", runtimeRoot);
  let worker;
  let failure;
  let unavailable = false;
  const deadline = performance.now() + 5 * 60_000;
  // A bounded wait also handles an interrupted worker/model download.
  async function waitFor(operation, ms) {
    let timer;
    try {
      return await Promise.race([operation, failure, new Promise((_, reject) => {
        timer = setTimeout(() => reject(new DOMException("OCR timeout", "TimeoutError")), ms);
      })]);
    } finally { clearTimeout(timer); }
  }
  async function start() {
    const {default: tesseract} = await import(new URL("tesseract.esm.min.js", assets).href);
    let rejectWorker;
    failure = new Promise((_, reject) => { rejectWorker = reject; });
    const creation = tesseract.createWorker(["eng", "fra", "spa"], 1, {
      workerPath: new URL("worker.min.js", assets).href,
      langPath: assets.href,
      // Tesseract picks the bundled SIMD LSTM core when supported and the scalar core otherwise.
      corePath: assets.href,
      workerBlobURL: false, cacheMethod: "none",
      errorHandler: () => rejectWorker(new Error("OCR unavailable"))
    });
    try {
      return await waitFor(creation, Math.min(90000, Math.max(1, deadline - performance.now())));
    } catch (error) {
      // If initialization finishes after our deadline, release its worker too.
      creation.then(lateWorker => lateWorker.terminate()).catch(() => {});
      throw error;
    }
  }
  async function stop() {
    if (worker) {
      try { await worker.terminate(); } catch { /* Worker already exited. */ }
      worker = null;
    }
  }
  progress("ocr", 0, tasks.length);
  const read = py.globals.get("ocr_image");
  try {
    for (const [index, task] of tasks.entries()) {
      let state = "skipped";
      let text = "";
      let proxy;
      try {
        if (unavailable) {
          state = "failed";
        } else if (performance.now() < deadline) {
          proxy = read(task.id, task.page);
          const bytes = proxy.toJs();
          if (bytes.length) {
            if (!worker) {
              try { worker = await start(); } catch (error) { unavailable = true; throw error; }
            }
            const remaining = Math.max(1, deadline - performance.now());
            const {data} = await waitFor(worker.recognize(bytes), Math.min(60000, remaining));
            text = (data.text || "").trim().slice(0, 60000);
            // Avoid treating a lone glyph or poor-quality guess as a readable source.
            state = data.confidence >= 45 && (text.match(/[\p{L}\p{N}]/gu) || []).length >= 3 ? "read" : "blank";
          }
        }
      } catch (error) {
        state = worker && error.name === "TimeoutError" ? "timed_out" : "failed";
        // A timeout or a malformed image only affects that page. A fresh worker
        // can still read the next one within the remaining archive time budget.
        if (worker) await stop();
      } finally { proxy?.destroy(); }
      results.push({...task, state, ...(state === "read" ? {text} : {})});
      progress("ocr", index+1, tasks.length);
    }
  } finally {
    read.destroy();
    await stop();
  }
  return results;
}
