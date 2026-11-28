export const publicWorkspace = "https://4onv.github.io/Particulars/";

export function parseWorkspace(value) {
  try {
    const url = new URL(value?.trim() || publicWorkspace);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password || url.search || url.hash) {
      return null;
    }
    if (!url.pathname.endsWith("/")) url.pathname += "/";
    return url;
  } catch {
    return null;
  }
}

export function inWorkspace(address, workspace) {
  try {
    const url = new URL(address);
    return !url.username && !url.password && url.origin === workspace.origin &&
      (url.pathname === workspace.pathname.slice(0, -1) || url.pathname.startsWith(workspace.pathname));
  } catch {
    return false;
  }
}

export function dossierMessage(raw) {
  try {
    const msg = JSON.parse(raw);
    if (msg?.type === "share-dossier" && ["json", "csv"].includes(msg.format) &&
        typeof msg.content === "string" && msg.content.length) return msg;
  } catch {
    // Other WebView messages do not represent a dossier export.
  }
  return null;
}
