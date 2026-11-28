/* Run OCR inside the import worker. Only first-party static model files are requested. */
export async function transcribe(py, tasks, runtimeRoot, progress) {
  const results = [];
  if (!tasks.length) return results;
  const assets = new URL("ocr/", runtimeRoot);
  let worker;
  let failure;
  let unavailable = false;
  let restarts = 0;
  // A bounded wait also handles an interrupted worker/model download.
  async function waitFor(operation, ms) {
    let timer;
    try {
      return await Promise.race([operation, failure, new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error("OCR timeout")), ms);
      })]);
    } finally { clearTimeout(timer); }
  }
  async function start() {
    const {default: tesseract} = await import(new URL("tesseract.esm.min.js", assets).href);
    let rejectWorker;
    failure = new Promise((_, reject) => { rejectWorker = reject; });
    return waitFor(tesseract.createWorker(["eng", "fra"], 1, {
      workerPath: new URL("worker.min.js", assets).href,
      langPath: assets.href,
      corePath: new URL("tesseract-core-lstm.wasm.js", assets).href,
      workerBlobURL: false, cacheMethod: "none",
      errorHandler: () => rejectWorker(new Error("OCR unavailable"))
    }), 90000);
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
        } else {
          proxy = read(task.id, task.page);
          const bytes = proxy.toJs();
          if (bytes.length) {
            if (!worker) {
              try { worker = await start(); } catch (error) { unavailable = true; throw error; }
            }
            const {data} = await waitFor(worker.recognize(bytes), 35000);
            text = (data.text || "").trim().slice(0, 60000);
            // Avoid treating a lone glyph or poor-quality guess as a readable source.
            state = data.confidence >= 45 && (text.match(/[\p{L}\p{N}]/gu) || []).length >= 3 ? "read" : "blank";
          }
        }
      } catch {
        state = "failed";
        // A malformed scan can crash the decoder. Give later pages a fresh worker.
        if (worker) {
          await stop();
          if (++restarts > 2) unavailable = true;
        }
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
