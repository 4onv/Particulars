/* Compare the detector's findings in two local dossiers. Flag IDs only address links within a revision. */
(() => {
  const t = (en, fr, es) => ({en, fr, es})[document.documentElement.lang] || en;
  const dossierPath = "downloads/particulars-dossier.json";
  const partKinds = new Set(["CONFLICT_ORIGIN", "UNKNOWN_ORIGIN", "DRAFT_UNVERIFIED", "DRAFT_CONFLICT"]);

  function parse(source, product) {
    let value;
    try { value = JSON.parse(source); } catch { /* Older prepared packs can lack a dossier. */ }
    if (value?.product_line !== product || !Array.isArray(value.flags) || !Array.isArray(value.inputs) ||
        !value.flags.every(f => f && ["kind","subject_ref","message","severity"].every(k => typeof f[k] === "string") &&
          Number.isSafeInteger(f.id) && f.id > 0)) throw new Error("revision-dossier");
    return value;
  }

  function identity(flag) {
    const {kind, subject_ref: subject, message} = flag;
    // A supplier can have several missing invoices, or a part more than one missing attachment.
    // Keep these independent even when their amounts, dates or extraction order change.
    let detail = "";
    if (kind === "MISSING_DOCUMENT") {
      const invoice = /^AP register lists invoice (.+?) \(vendor /.exec(message);
      const attachment = /^Attachment '(.*?)' is referenced by (.*?) and has no linked supplier response/.exec(message);
      detail = invoice?.[1] ?? (attachment ? [attachment[1], attachment[2]] : message);
    } else if (kind === "PUBLIC_CLAIM_CONFLICT") {
      detail = /^Review the claim '(.*?)' against/.exec(message)?.[1] ?? message;
    } else if (kind === "BOM_MAPPING") {
      detail = message;
    } else if (kind === "NEAR_DUPLICATE") {
      const copy = / looks like a scanned\/degraded copy of (.*?) \(invoice (.*?) vs (.*?), similarity /.exec(message);
      if (copy) return JSON.stringify([kind, [subject, copy[1]].sort(), [copy[2], copy[3]].sort()]);
      detail = message;
    } else if (kind === "DUPLICATE_FILE") {
      const other = / is byte-identical \(same SHA-256\) to (.*?) - kept one canonical copy/.exec(message);
      if (other) return JSON.stringify([kind, ...[subject, other[1]].sort()]);
      detail = message;
    } else if (!partKinds.has(kind) && !["EXPIRED_CERT","UNKNOWN_VENDOR","NO_BOM","CURRENCY_GAP","UNREADABLE_DOCUMENT"].includes(kind)) {
      detail = message;
    }
    return JSON.stringify([kind, subject, detail]);
  }

  function compare(before, after) {
    function buckets(dossier) {
      const groups = new Map();
      for (const flag of dossier.flags) {
        if (flag.severity === "info") continue;
        const key = identity(flag);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(flag);
      }
      return groups;
    }
    const older = buckets(before), newer = buckets(after);
    const result = {cleared: [], remaining: [], added: []};
    for (const key of new Set([...older.keys(), ...newer.keys()])) {
      const left = older.get(key) || [], right = newer.get(key) || [];
      const unmatched = [];
      for (const previous of left) {
        const same = right.findIndex(f => f.message === previous.message);
        if (same !== -1) result.remaining.push({previous, latest: right.splice(same, 1)[0]});
        else unmatched.push(previous);
      }
      for (const previous of unmatched) {
        if (right.length) result.remaining.push({previous, latest:right.shift()});
        else result.cleared.push({previous});
      }
      for (const latest of right) result.added.push({latest});
    }
    // A supplier can move the same certificate into a different folder. Fall back
    // to its content hash only when exactly one unmatched finding on each side fits.
    function uniqueSources(rows, side) {
      const sources = new Map();
      for (const row of rows) {
        const f = row[side];
        if (!/^[0-9a-f]{64}$/.test(f.source_sha256) || !["EXPIRED_CERT", "UNREADABLE_DOCUMENT", "BOM_MAPPING"].includes(f.kind)) continue;
        const key = JSON.stringify([f.kind, f.source_sha256, f.kind === "BOM_MAPPING" ? f.message : ""]);
        sources.set(key, sources.has(key) ? null : f);
      }
      return sources;
    }
    const oldSources = uniqueSources(result.cleared, "previous"), newSources = uniqueSources(result.added, "latest");
    const pairedOld = new Set(), pairedNew = new Set();
    for (const [key, previous] of oldSources) {
      const latest = newSources.get(key);
      if (previous && latest) { result.remaining.push({previous, latest}); pairedOld.add(previous); pairedNew.add(latest); }
    }
    result.cleared = result.cleared.filter(row => !pairedOld.has(row.previous));
    result.added = result.added.filter(row => !pairedNew.has(row.latest));
    return result;
  }

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function render(panel, {previous, latest, before, after, baseURL, latestURL}) {
    const groups = compare(before, after);
    const materials = new Map(after.inputs.map(i => [i.component, i]));
    const title = element("h2", t("What changed in the ZIP?", "Qu’est-ce qui a changé dans le ZIP ?", "¿Qué cambió en el ZIP?"));
    title.id = "revision-title";
    const makeLink = (label, url, className) => {
      const link = element("a", label, className);
      link.href = url;
      return link;
    };
    const list = element("div", undefined, "revision-groups");
    const labels = {
      cleared: t("No longer flagged", "Signalements disparus", "Ya no se detectan"),
      remaining: t("Still flagged", "Toujours signalés", "Se siguen detectando"),
      added: t("New flags", "Nouveaux signalements", "Alertas nuevas")
    };
    const previousLabel = t("Earlier", "Avant", "Anterior"), latestLabel = t("Updated", "Après", "Actualizado");
    for (const [key, rows] of Object.entries(groups)) {
      const group = element(rows.length ? "details" : "div", undefined, "revision-group");
      const summary = element(rows.length ? "summary" : "div", undefined, "revision-summary");
      summary.append(element("span", labels[key]), element("strong", String(rows.length)));
      group.append(summary);
      if (rows.length) {
        const items = element("ul");
        for (const {previous: oldFlag, latest: newFlag} of rows) {
          const flag = newFlag || oldFlag;
          const item = element("li");
          item.append(element("strong", flag.subject_ref));
          const localize = message => window.ParticularsText?.(message) || message;
          item.append(element("p", localize(flag.message)));
          if (!newFlag && partKinds.has(flag.kind) && !materials.has(flag.subject_ref)) {
            item.append(element("small", t("Part absent from the updated bill of materials.", "Pièce absente de la nomenclature mise à jour.", "La pieza ya no figura en la lista de materiales.")));
          }
          const references = element("div", undefined, "revision-links");
          if (oldFlag) references.append(makeLink(previousLabel + " #" + oldFlag.id, new URL("flags/all/#flag-" + oldFlag.id, baseURL)));
          if (newFlag) references.append(makeLink(latestLabel + " #" + newFlag.id, new URL("flags/all/#flag-" + newFlag.id, latestURL)));
          if (!newFlag && partKinds.has(flag.kind) && materials.has(flag.subject_ref)) {
            const material = materials.get(flag.subject_ref);
            const url = new URL("input/" + encodeURIComponent(material.component) + "/", latestURL);
            references.append(makeLink(t("Review updated material", "Voir la matière mise à jour", "Revisar el material actualizado"), url));
          }
          item.append(references);
          items.append(item);
        }
        group.append(items);
      }
      list.append(group);
    }
    const sources = element("div", undefined, "revision-versions");
    sources.append(element("div", previousLabel + " · " + (previous.archive || previous.workspace)),
      element("div", latestLabel + " · " + (latest.archive || latest.workspace)));
    const actions = element("div", undefined, "revision-links");
    actions.append(makeLink(t("Open updated workspace", "Ouvrir la version mise à jour", "Abrir la versión actualizada"), latestURL, "button primary"),
      makeLink(t("Open earlier workspace", "Ouvrir la version précédente", "Abrir la versión anterior"), baseURL, "button"));
    panel.dataset.verbatim = "";
    panel.replaceChildren(title, element("p", latest.workspace + " · " + latest.product), sources,
      element("p", t("Compare issues detected in each full archive. A flag can disappear when evidence changes or a part is removed. Review decisions and informational notes are excluded.",
        "Comparez les problèmes détectés dans chaque archive complète. Un signalement peut disparaître si un justificatif change ou si une pièce est retirée. Les décisions et les notes informatives sont exclues.",
        "Compara los problemas detectados en cada archivo completo. Una alerta puede desaparecer si cambia la evidencia o se elimina una pieza. Se excluyen las decisiones y notas informativas.")), list, actions);
    panel.hidden = false;
  }
  window.ParticularsRevisions = {dossierPath, parse, render};
})();
