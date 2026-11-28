const test = require("node:test");
const assert = require("node:assert/strict");
global.window = globalThis;
require("../app/static/evidence-assistant-engine.js");

const record = {
  component: "TEST-42", status: "unknown", country: null, stage: "draft",
  requestClaim: 8, invoice: "DEMO-12", attachment: "A-1",
  sources: [{id: "3-8", kind: "attachment_ref", doc_id: 3, claim_id: 8}]
};
const ask = (q, context = record, lang = "en") => window.ParticularsEvidence.ask(q, context, lang);

test("free-form questions route across languages and stay within the open record", () => {
  for (const [question, intent] of [
    ["Which nation did this originate in?", "origin"],
    ["Quels papiers nous manquent encore ?", "gap"],
    ["How should I follow up with this vendor?", "next"],
    ["Je veux lire les passages cités", "sources"],
    ["¿En qué país se hizo esta pieza?", "origin"],
    ["¿Qué documentos nos siguen faltando?", "gap"],
    ["¿Qué me recomiendas revisar después?", "next"],
    ["Quiero ver el texto original de la factura", "sources"],
    ["¿Cuánto vale un boleto?", "unsupported"],
    ["Will it rain on Wednesday?", "unsupported"],
    ["Where was OTHER-93 made?", "unsupported"],
  ]) assert.equal(ask(question).intent, intent, question);
  const gap = ask("What paperwork is missing?", record, "fr");
  assert.match(gap.answer, /facture DEMO-12/);
  assert.deepEqual(gap.citations, ["3-8"]);
  const spanish = ask("¿Qué evidencia falta?", record, "es");
  assert.match(spanish.answer, /factura DEMO-12.*anexo A-1/);
  assert.deepEqual(spanish.citations, gap.citations);
});

test("a conflicting material cites both current origins and excludes a rejected statement", () => {
  const conflict = {...record, status: "conflict", stage: null, sources: [
    {id: "1-1", kind: "origin", doc_id: 1, usable: false, rejected: true, country: "US"},
    {id: "2-2", kind: "origin", doc_id: 2, usable: true, country: "MX"},
    {id: "3-3", kind: "mill", doc_id: 3, usable: true, country: "CA"}
  ]};
  const result = ask("Which country manufactured it?", conflict);
  assert.deepEqual(result.citations, ["2-2", "3-3"]);
  assert.match(result.answer, /Mexico/);
  assert.match(result.answer, /Canada/);
  assert.match(result.answer, /unresolved/);
  const spanish = ask("¿Cuál es el país de origen?", conflict, "es");
  assert.deepEqual(spanish.citations, result.citations);
  assert.match(spanish.answer, /México \/ Canadá/);
  assert.match(spanish.answer, /pendiente de revisión/);
});
