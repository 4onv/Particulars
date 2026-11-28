/* A supervised nearest-neighbour classifier routes questions to answers grounded in the
   open material record. Its English, French and Spanish training examples are authored for Particulars.
   The first question fits the TF-IDF index locally; no model download or network request. */
(() => {
  "use strict";

  const examples = {
    origin: [
      "Where does this material come from?", "Where was this part made?", "Country of origin",
      "Where did we source it?", "Which country manufactured the part?", "What is its origin status?",
      "Does the supplier say this was made in Canada?", "How certain are we about its origin?",
      "Why do the countries disagree?", "Do the sources conflict?", "Which countries are claimed?",
      "Is the origin verified or just declared?", "Is this Canadian or American?", "What is the provenance?",
      "What country is it from?", "Are the mill and invoice consistent?", "Has origin been confirmed?",
      "D’où vient cette matière ?", "Où a été fabriquée cette pièce ?", "Quel est le pays d’origine ?",
      "Quelle provenance le fournisseur déclare-t-il ?", "Est-ce fabriqué au Canada ?",
      "L’origine est-elle vérifiée ou déclarée ?", "Les pays indiqués sont-ils contradictoires ?",
      "Est-ce que les documents se contredisent ?", "Est-ce canadien ou américain ?",
      "Quel pays a produit cet article ?", "Connaît-on la provenance de la pièce ?",
      "¿De dónde viene este material?", "¿De dónde proviene este material?", "¿En qué país se fabricó esta pieza?",
      "¿Cuál es el país de origen?", "¿Qué origen declaró el proveedor?", "¿Por qué los documentos indican países distintos?",
      "¿Está confirmado el origen?", "¿Es de México, Canadá o Estados Unidos?", "¿Dónde se produjo este componente?"
    ],
    gap: [
      "What evidence is missing?", "What's missing?", "Which attachment is absent?",
      "What paperwork do we still need?", "Is the declaration on file?", "Which document is outstanding?",
      "What's blocking verification?", "What information is lacking?", "Why isn't it verified yet?",
      "Is there a gap in the evidence?", "Which records are incomplete?", "What do we need from the supplier?",
      "Do we have the referenced attachment?", "What proof is still required?", "Anything missing?",
      "Which proofs are we waiting to receive?", "What do we lack for this material?", "What is holding up approval?",
      "Is the origin review blocked?", "What's outstanding before we sign off?",
      "Quel justificatif manque-t-il ?", "Que manque-t-il au dossier ?", "Quelles preuves manquent ?",
      "La pièce jointe est-elle absente ?", "A-t-on reçu la déclaration ?", "Quel document attend-on encore ?",
      "Pourquoi la vérification est-elle bloquée ?", "Que doit fournir le fournisseur ?",
      "Le dossier est-il incomplet ?", "Qu’est-ce qui empêche la vérification ?",
      "Manque-t-il une pièce justificative du fournisseur ?", "Quel document de preuve manque pour confirmer l’origine ?",
      "¿Qué evidencia falta?", "¿Qué documentación falta?", "¿Qué comprobante nos hace falta?", "¿Qué documentos están pendientes?",
      "¿Qué pruebas faltan?", "¿Qué impide verificar el origen?", "¿Falta alguna declaración del proveedor?",
      "¿La factura tiene todos sus anexos?", "¿Qué documento necesitamos todavía?"
    ],
    next: [
      "What should I check next?", "Next step", "What should I do now?", "How do I resolve this?",
      "Which action do you recommend?", "What should the buyer ask the supplier to do?",
      "How do I follow up?", "How can I verify the record?", "What should I compare?",
      "How do we clear the discrepancy?", "What's the next action for this review?",
      "How should we move this case forward?", "How can the buyer make progress?",
      "What do I do about the missing paperwork?", "How should I review this material?",
      "Que dois-je vérifier ensuite ?", "Quelle est la prochaine étape ?", "Comment procéder ?",
      "Comment résoudre ce problème ?", "Que devrais-je faire maintenant ?", "Comment relancer le fournisseur ?",
      "Comment vérifier la déclaration ?", "Que dois-je comparer ?", "Quelle action recommandez-vous ?",
      "Comment terminer cet examen ?", "Que faire du document manquant ?",
      "Comment faire avancer la vérification ?", "Par où commencer l’examen ?", "Une fois la réponse reçue, que faire ?",
      "¿Qué debo revisar a continuación?", "¿Qué debo revisar después?", "¿Cuál es el siguiente paso?", "¿Cómo resuelvo esta discrepancia?",
      "¿Cómo le doy seguimiento?", "¿Qué debo comparar?", "¿Qué hago ahora?", "¿Cómo verifico esta declaración?",
      "¿Cómo puedo avanzar con la revisión?"
    ],
    sources: [
      "Which sources should I read?", "Show me the evidence", "What documents support this record?",
      "Where can I find the supporting invoice?", "Show me the original source", "Can you cite the certificate?",
      "Give me the exact passage", "Where's the reference?", "Which records back up this claim?",
      "Point me to the paperwork", "Show citations", "Which source can I open?",
      "What evidence do we have on file?", "What does the invoice say?", "Quote the original document",
      "Let me see the original declaration", "Find the citation behind the claim", "Locate the source evidence",
      "I want to read the actual statement", "Which page supports the finding?",
      "Quelles sources dois-je consulter ?", "Montrez-moi les justificatifs", "Où se trouve la facture ?",
      "Citez le passage original", "Quelle preuve appuie la déclaration ?", "Voir les références",
      "Quels documents puis-je lire ?", "Quelles pièces justificatives avons-nous ?",
      "Que dit la facture ?", "Où est le certificat source ?", "Pouvez-vous citer le document ?",
      "Où puis-je voir le passage cité ?", "Je veux lire la preuve écrite", "Voir la déclaration originale",
      "Dans quelle pièce puis-je trouver cet extrait ?", "Afficher les passages justificatifs",
      "¿Qué fuentes debo consultar?", "Muéstrame los documentos de respaldo", "¿Qué dice la factura?",
      "Quiero leer el documento original", "Ver las fuentes citadas", "¿Dónde encuentro el certificado?",
      "Muéstrame el fragmento exacto", "¿En qué página aparece la declaración?"
    ],
    unsupported: [
      "What will the weather be tomorrow?", "Where did pizza come from?", "What should I eat?",
      "Write a poem", "Tell a joke", "Show me a recipe", "Who won the game?", "What is the price?",
      "What is the delivery date?", "When will it arrive?", "Calculate customs duties",
      "Does this qualify for preferential treatment?", "Can I legally certify this shipment?",
      "What is the tariff rate?", "How much does it weigh?", "Compute regional value content",
      "What is the HS code?", "Who invented it?", "Approve the claim", "Change the country to Canada",
      "Where is the warehouse?", "What are the dimensions?", "What is the company's email?",
      "Download my files", "Export a spreadsheet", "Who is the prime minister?", "What is the capital city?",
      "What is my next appointment?", "Where is the next train?", "Book a flight", "What comes next on my calendar?",
      "Quel temps fera-t-il demain ?", "D’où vient la pizza ?", "Raconte une blague", "Écris un poème",
      "Quel est le prix ?", "Quand arrivera la livraison ?", "Quels sont les droits de douane ?",
      "Peut-on certifier légalement cet envoi ?", "Calcule la teneur en valeur régionale",
      "Quel est le code SH ?", "Approuve la déclaration", "Change le pays d’origine", "Quelle est son adresse ?",
      "Peux-tu approuver la pièce pour moi ?", "Modifie ce dossier", "Peux-tu signer la déclaration ?",
      "¿Cómo estará el clima?", "Escribe un poema", "¿Cuándo llega el envío?", "Calcula los aranceles",
      "¿Puedo certificar legalmente este envío?", "¿Cuánto cuesta?", "Cambia el origen a México",
      "Aprueba esta declaración", "¿Cuál es la fracción arancelaria?", "Calcula el valor de contenido regional"
    ]
  };
  const ignored = new Set(("a an the this that it its my me we to of in for and is are was be as can you " +
    "de du des le la les un une ce cet cette ces l d est il elle t a je en au aux on nous vous " +
    "qui mon mes sa son cela quels quelles their would these that they me el los las del al se su sus esta este una unos unas mi es por para y").split(" "));

  // Whole words keep terminology distinct; character trigrams capture inflections,
  // accents and minor spelling differences without a downloadable language model.
  function features(text) {
    const words = text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .match(/[a-z]+/g) || [];
    const counts = new Map();
    let previous = "";
    for (const word of words) {
      if (ignored.has(word)) continue;
      counts.set(word, 1);
      if (previous) counts.set(previous + " " + word, 0.65);
      previous = word;
      if (word.length < 3) continue;
      const padded = "^" + word + "$";
      for (let i = 0; i <= padded.length - 3; i++) {
        counts.set("~" + padded.slice(i, i + 3), 0.38);
      }
    }
    return counts;
  }

  function fitClassifier() {
    const rows = Object.entries(examples).flatMap(([label, questions]) =>
      questions.map(question => ({label, vector: features(question)})));
    const frequencies = new Map();
    for (const {vector} of rows) {
      for (const feature of vector.keys()) frequencies.set(feature, 1 + (frequencies.get(feature) || 0));
    }
    function normalize(vector) {
      let squared = 0;
      for (const [key, count] of vector) {
        const weight = count * (1 + Math.log((rows.length + 1) / (1 + (frequencies.get(key) || 0))));
        vector.set(key, weight);
        squared += weight * weight;
      }
      const norm = Math.sqrt(squared) || 1;
      for (const [key, weight] of vector) vector.set(key, weight / norm);
      return vector;
    }
    for (const row of rows) normalize(row.vector);
    return question => {
      const query = normalize(features(question));
      const neighbours = {};
      for (const {label, vector} of rows) {
        let similarity = 0;
        for (const [feature, weight] of query) similarity += weight * (vector.get(feature) || 0);
        (neighbours[label] ||= []).push(similarity);
      }
      const ranked = Object.entries(neighbours).map(([label, scores]) => {
        scores.sort((a, b) => b - a);
        return {label, best: scores[0], vote: scores[0] + 0.35 * scores[1] + 0.15 * scores[2]};
      }).sort((a, b) => b.vote - a.vote);
      const [winner, runnerUp] = ranked;
      return winner.best >= 0.22 && winner.vote - runnerUp.vote >= 0.035 ? winner.label : "unsupported";
    };
  }

  let classify;
  function ask(question, context, language) {
    const locale = {en: "en-CA", fr: "fr-CA", es: "es-MX"}[language] || "en-CA";
    const say = (en, fr, es) => language === "es" ? es : language === "fr" ? fr : en;
    const reply = (intent, answer, sources = []) => ({intent, answer, citations: sources.map(s => s.id)});
    classify ||= fitClassifier();
    const text = String(question || "").trim().slice(0, 500);
    const item = context.component;
    // A question that explicitly names a different part needs that part's record.
    const itemNumbers = text.match(/\b[a-z]{2,}(?:-[a-z0-9]+)+\b/gi) || [];
    const differentItem = itemNumbers.some(code => /\d/.test(code) &&
      ![item, context.attachment, context.invoice].some(value => value && value.toUpperCase() === code.toUpperCase()));
    const intent = differentItem ? "unsupported" : classify(text);
    if (intent === "unsupported") {
      return reply(intent, say(
        `I can look up the origin, missing evidence, sources or next review step for ${item}. Which would you like to check?`,
        `Je peux consulter l’origine, les justificatifs manquants, les sources ou la prochaine étape pour ${item}. Que voulez-vous vérifier ?`,
        `Puedo consultar el origen de ${item}, la evidencia que falta, las fuentes o el siguiente paso de la revisión. ¿Qué quieres revisar?`));
    }

    const sources = context.sources;
    const origins = sources.filter(s => s.usable).sort((a, b) => Number(b.approved) - Number(a.approved));
    const region = code => {
      if (!/^[A-Z]{2}$/.test(code)) return code;
      try { return new Intl.DisplayNames([locale], {type: "region"}).of(code); }
      catch { return code; }
    };
    const current = sources.filter(s => !s.rejected && !s.historical);
    const ref = current.find(s => s.claim_id === context.requestClaim && s.kind === "attachment_ref");
    const received = current.find(s => s.doc_id === context.replyDoc);
    const countries = [...new Set(origins.map(s => s.country))];
    const byCountry = countries.map(code => origins.find(s => s.country === code));
    if (context.status === "conflict" && byCountry.length > 1) {
      const list = byCountry.map(s => region(s.country)).join(" / ");
      const conflict = say(`Current sources for ${item} give different origins (${list}).`,
        `Les sources actuelles de ${item} indiquent des origines différentes (${list}).`,
        `Las fuentes actuales de ${item} indican distintos países de origen (${list}).`);
      const action = say("Compare the cited statements and match each to the part and shipment before choosing a country.",
        "Comparez les passages cités et vérifiez la pièce et l’envoi visés avant de retenir un pays.",
        "Compara las declaraciones citadas y comprueba a qué pieza y a qué envío corresponde cada una antes de elegir un país.");
      const details = {
        origin: say("The record leaves the country unresolved.", "Le pays reste indéterminé dans le dossier.",
          "El país de origen sigue pendiente de revisión."),
        gap: say("The record still needs a review decision explaining which source applies to this part.",
          "Il reste à consigner une décision qui précise quelle source s’applique à cette pièce.",
          "Falta registrar una decisión que explique qué fuente corresponde a esta pieza."),
        next: action,
        sources: say("Read one cited passage for each country below.", "Consultez ci-dessous un passage cité pour chaque pays.",
          "Abre los fragmentos citados abajo para consultar la evidencia de cada país.")
      };
      return reply(intent, conflict + " " + details[intent], byCountry);
    }
    if (origins.length && ["verified", "declared"].includes(context.status)) {
      const verified = context.status === "verified";
      const country = region(context.country);
      const proof = verified ? say(`The reviewed origin for ${item} is ${country}.`, `Origine vérifiée de ${item} : ${country}.`,
        `El país de origen verificado de ${item} es ${country}.`)
        : say(`The current evidence for ${item} lists ${country}. Its origin is recorded as declared.`,
          `Les justificatifs actuels de ${item} indiquent le pays suivant : ${country}. L’origine est déclarée.`,
          `La documentación actual de ${item} indica ${country} como país de origen declarado.`);
      const suggestion = verified
        ? say("Open the cited source to check the wording used in the dossier.", "Ouvrez la source citée pour vérifier le passage repris dans le dossier.",
          "Abre la fuente citada para comprobar el texto que se usó en el expediente.")
        : say("Check the cited wording against the part number before approving it.", "Vérifiez le passage cité et le numéro de pièce avant d’approuver la déclaration.",
          "Comprueba que el fragmento citado corresponde al número de pieza antes de aprobar la declaración.");
      const gap = verified ?
        say("The record already has approved origin evidence.", "Le dossier contient déjà un justificatif d’origine approuvé.",
          "El expediente ya contiene evidencia de origen aprobada.")
        : say("The remaining step is a reviewer’s verification of the declaration.", "Il reste à faire vérifier la déclaration par une personne.",
          "Aún falta que una persona revise la declaración.");
      const matches = origins.filter((source, i) => origins.findIndex(s => s.doc_id === source.doc_id) === i).slice(0, 3);
      const details = {
        origin: proof,
        gap: gap + " " + (verified ? proof : suggestion),
        next: suggestion + " " + proof,
        sources: say(`The cited passages link ${item} to ${country}. Open a source to inspect the original.`,
          `Les passages cités relient ${item} au pays suivant : ${country}. Ouvrez une source pour lire l’original.`,
          `Los fragmentos citados vinculan ${item} con ${country}. Abre una fuente para consultar el documento original.`)
      };
      return reply(intent, details[intent], matches);
    }
    const unknown = say(`The origin of ${item} is unverified.`, `L’origine de ${item} reste à vérifier.`,
      `El origen de ${item} sigue sin verificarse.`);
    const scans = current.filter(s => s.ocrPending && ["origin", "mill", "invoice_heat", "mill_heat"].includes(s.kind));
    if (scans.length && !ref && !received) {
      return reply(intent, unknown + " " + say(
        "A scan contains a possible origin or lot reference. Compare the transcription with the original scan and verify the part before approving the evidence.",
        "Un document numérisé contient une origine ou un numéro de lot possible. Comparez la transcription avec le document original et vérifiez la pièce avant d’approuver le justificatif.",
        "Un documento escaneado contiene una posible referencia al origen o al lote. Compara la transcripción con el original y verifica la pieza antes de aprobar la evidencia."), scans.slice(0, 3));
    }
    if (context.stage === "received" && received) {
      const onFile = say(`The supplier’s reply to invoice ${context.invoice} is on file.`,
        `La réponse du fournisseur à la facture ${context.invoice} est au dossier.`,
        `La respuesta del proveedor sobre la factura ${context.invoice} ya está en el expediente.`);
      const details = {
        origin: unknown + " " + onFile,
        gap: onFile + " " + say("A reviewer still needs to cite the exact country-of-origin statement.",
          "Une personne doit encore citer le passage précis qui indique le pays d’origine.",
          "Aún falta que una persona cite el fragmento exacto que indica el país de origen."),
        next: say("Open the supplier reply, match the part number, then select the exact words that state the country of origin.",
          "Ouvrez la réponse du fournisseur, vérifiez le numéro de pièce et relevez le passage qui indique le pays d’origine.",
          "Abre la respuesta del proveedor, verifica el número de pieza y selecciona las palabras exactas que indican el país de origen."),
        sources: onFile + " " + say("Read it alongside the original invoice reference.", "Consultez-la avec la référence dans la facture d’origine.",
          "Léela junto con la referencia en la factura original.")
      };
      return reply(intent, details[intent], [received, ref].filter(Boolean));
    }
    if (context.stage === "draft" && ref) {
      const invoice = say(`Invoice ${context.invoice} refers to attachment ${context.attachment}.`,
        `La facture ${context.invoice} renvoie à la pièce jointe ${context.attachment}.`,
        `La factura ${context.invoice} hace referencia al anexo ${context.attachment}.`);
      const details = {
        origin: unknown + " " + invoice,
        gap: invoice + " " + say("The supplier declaration referenced there is missing from this record.",
          "La déclaration du fournisseur qui y est mentionnée manque au dossier.",
          "La declaración del proveedor mencionada en la factura falta en este expediente."),
        next: say(`Ask the supplier for attachment ${context.attachment} to invoice ${context.invoice}. Include part number ${item} in the request.`,
          `Demandez au fournisseur la pièce jointe ${context.attachment} de la facture ${context.invoice}. Précisez le numéro de pièce ${item} dans la demande.`,
          `Solicita al proveedor el anexo ${context.attachment} de la factura ${context.invoice}. Incluye el número de pieza ${item} en la solicitud.`),
        sources: invoice + " " + say("Open the cited invoice line to see exactly what the supplier referenced.",
          "Ouvrez la ligne de facture citée pour vérifier la référence du fournisseur.",
          "Abre la línea citada de la factura para ver a qué documento se refiere el proveedor.")
      };
      return reply(intent, details[intent], [ref]);
    }
    const ambiguous = current.find(s => s.ambiguous && ["origin", "mill", "attachment_ref"].includes(s.kind));
    if (ambiguous) {
      return reply(intent, unknown + " " + say(
        "The source still needs an item-level match. Ask the supplier to name this part on its declaration.",
        "La source reste à associer à cette pièce. Demandez au fournisseur d’inscrire ce numéro de pièce sur sa déclaration.",
        "Falta vincular la fuente con esta pieza. Pide al proveedor que incluya el número de pieza en su declaración."), [ambiguous]);
    }
    const excluded = sources.find(s => ["origin", "mill"].includes(s.kind) && (s.rejected || s.historical));
    if (excluded) {
      const reason = excluded.rejected ?
        say("The cited origin statement was rejected.", "La déclaration d’origine citée a été rejetée.",
          "La declaración de origen citada fue rechazada.") :
        say("The cited origin statement belongs to a previous period.", "La déclaration d’origine citée concerne une période antérieure.",
          "La declaración de origen citada corresponde a un periodo anterior.");
      return reply(intent, unknown + " " + reason + " " + say(
        "Request a current declaration for this part.", "Demandez une déclaration à jour pour cette pièce.",
        "Solicita una declaración vigente para esta pieza."), [excluded]);
    }
    const lead = current.find(s => s.kind === "uncertainty") || current.find(s => s.kind === "draft") ||
      current.find(s => s.kind === "invoice_no");
    const gap = say("The record has no current item-specific origin statement.",
      "Le dossier ne contient aucune déclaration d’origine actuelle pour cette pièce.",
      "El expediente carece de una declaración de origen vigente para esta pieza.");
    const next = say("Ask for a supplier declaration that identifies the part and country.",
      "Demandez une déclaration qui précise la pièce et son pays d’origine.",
      "Solicita una declaración del proveedor que indique la pieza y su país de origen.");
    const sourceDescription = {
      draft: say("The cited draft is an unconfirmed lead.", "Le brouillon cité fournit une piste à confirmer.",
        "El borrador citado ofrece una pista pendiente de confirmar."),
      uncertainty: say("The cited source records uncertainty about this material.", "Le document cité signale une incertitude sur cette matière.",
        "La fuente citada expresa dudas sobre el origen de este material."),
      invoice_no: say("The invoice identifies the transaction.", "La facture identifie la transaction.",
        "La factura identifica la transacción.")
    };
    const details = {
      origin: unknown + " " + gap, next, gap,
      sources: lead ? sourceDescription[lead.kind] + " " + gap : say(
        "There is no linked origin document to open for this part.", "Aucun justificatif d’origine n’est lié à cette pièce.",
        "No hay ningún documento de origen vinculado a esta pieza.")
    };
    return reply(intent, details[intent], lead ? [lead] : []);
  }

  window.ParticularsEvidence = Object.freeze({ask});
})();
