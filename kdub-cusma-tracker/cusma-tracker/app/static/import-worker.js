// One dedicated worker owns one import. The window terminates it on cancel or completion.
// Runtime assets are static same-origin GETs. The selected File stays in worker memory.
const runtimeRoot = new URL("browser-runtime/", import.meta.url);
const archivePath = "/work/company.zip";
const stages = {unpack: "reading", index: "reading", extract: "extracting", reconcile: "matching", render: "rendering"};
let runtime;
let release;
let selected = false;
let busy = false;
let archiveName = "";
let workspaceName = "";
let lastStage = "";
let lastProgress = 0;
let ocrRequested = false;

function progress(stage, current = 0, total = 0) {
  const now = performance.now();
  if (stage === lastStage && current > 1 && current !== total && now - lastProgress < 120) return;
  lastProgress = now;
  lastStage = stage;
  self.postMessage({type: "progress", stage, current, total});
}

async function asset(name, version) {
  // Names come from our build manifest. Keep even an invalid manifest on this origin.
  if (!/^[A-Za-z0-9_.-]+$/.test(name)) throw new Error("Invalid runtime file name.");
  const url = new URL(name, runtimeRoot);
  if (version) url.searchParams.set("v", version);
  const response = await fetch(url, {mode: "same-origin", cache: name === "runtime.json" ? "no-cache" : "default"});
  if (!response.ok) throw new Error("A required import runtime file is unavailable.");
  return response;
}

async function start() {
  progress("loading");
  const [meta, loader] = await Promise.all([
    asset("runtime.json").then(response => response.json()),
    import(new URL("pyodide.mjs", runtimeRoot).href)
  ]);
  const py = await loader.loadPyodide({indexURL: runtimeRoot.href, stdout() {}, stderr() {}});
  if (py.version !== meta.pyodide) throw new Error("The import engine and workspace versions differ.");
  const sitePackages = py.runPython("import sysconfig; sysconfig.get_path('purelib')");
  await Promise.all([
    py.loadPackage(meta.packages, {checkIntegrity: true}),
    ...meta.python_wheels.map(async name => {
      const bytes = await (await asset(name)).arrayBuffer();
      py.unpackArchive(bytes, "zip", {extractDir: sitePackages});
    }),
    asset("particulars.zip", meta.engine_version).then(async response => {
      py.FS.mkdirTree("/particulars");
      py.unpackArchive(await response.arrayBuffer(), "zip", {extractDir: "/particulars"});
    })
  ]);
  py.FS.mkdirTree("/work");
  py.FS.chdir("/work");
  py.globals.set("report_progress", (stage, current, total) => progress(stages[stage] || stage, current, total));
  py.runPython(`
import json
import sys
sys.path.insert(0, "/particulars/cusma-tracker")
from app.browser_analysis import analyze_archive, ocr_image, save_ocr_results
`);
  release = meta;
  return py;
}

self.onmessage = async ({data}) => {
  if (!data || busy || !["analyze", "select"].includes(data.type)) return;
  if (data.type === "analyze" && !(data.file instanceof Blob)) {
    self.postMessage({type: "error", code: "invalid_archive", message: "Choose a company ZIP file."});
    return;
  }
  if (data.type === "select" && !selected) {
    self.postMessage({type: "error", code: "invalid_archive", message: "Choose the source ZIP again."});
    return;
  }
  if (data.type === "analyze" && selected) {
    self.postMessage({type: "error", code: "invalid_archive", message: "Start a new import to open another archive."});
    return;
  }
  busy = true;
  try {
    runtime ||= start();
    const py = await runtime;
    if (data.type === "analyze") {
      progress("reading");
      archiveName = data.file.name?.replace(/\.zip$/i, "") || "";
      workspaceName = data.name || "";
      ocrRequested = data.ocr === true;
      py.FS.writeFile(archivePath, new Uint8Array(await data.file.arrayBuffer()), {canOwn: true});
      selected = true;
    }
    const options = {
      name: data.name ?? workspaceName,
      archive_name: archiveName,
      product: data.product || "",
      bom_columns: data.columns || data.bom_columns || {},
      supplier_aliases: data.supplier_aliases || {},
      ocr: ocrRequested,
      asset_versions: release.asset_versions
    };
    py.globals.set("options_json", JSON.stringify(options));
    const run = () => JSON.parse(py.runPython(`
json.dumps(analyze_archive("/work/company.zip", json.loads(options_json), report_progress), ensure_ascii=False)
`));
    let report = run();
    if (report.type === "ocr") {
      let results;
      try {
      const scanModule = new URL("./scan-ocr.js", import.meta.url);
      scanModule.searchParams.set("v", release.asset_versions["static/scan-ocr.js"]);
      const {transcribe} = await import(scanModule.href);
        results = await transcribe(py, report.tasks, runtimeRoot, progress);
      } catch {
        // Model assets are optional. A failed download must still leave a usable workspace.
        results = report.tasks.map(task => ({...task, state: "failed"}));
      }
      py.globals.set("ocr_results_json", JSON.stringify(results));
      py.runPython("save_ocr_results(json.loads(ocr_results_json)); del ocr_results_json");
      ocrRequested = options.ocr = false;
      py.globals.set("options_json", JSON.stringify(options));
      report = run();
    }
    self.postMessage(report);
  } catch (error) {
    // Document text, source paths and Python traces stay out of site logs.
    const engineStarted = Boolean(release);
    if (!engineStarted) runtime = undefined;
    self.postMessage({type: "error", code: engineStarted ? "analysis_failed" : "runtime_unavailable",
      message: engineStarted ? "The archive could not be processed. Check the ZIP and the bill of materials."
        : "The import engine could not start. Reconnect and try again."});
  } finally {
    busy = false;
  }
};
