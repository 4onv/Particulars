# Particulars

**Where do the parts in this bracket come from, and can you show me the evidence?**
Particulars helps a purchasing coordinator at a Canadian manufacturer answer that buyer question.
The workspace connects each material on a bill of materials to its reported country,
supplier evidence, review decision and regional value content estimate.

[Open Particulars on GitHub Pages](https://4onv.github.io/Particulars/)

## Architecture

On the public site, dropping a ZIP starts a Web Worker on the reviewer’s device.
Pyodide runs the Python pipeline there. It fingerprints files with SHA-256, extracts
claims with their source pages and quotations, and links them to bill-of-materials rows
using identifiers such as invoice and heat numbers. Python calculates regional value
content (RVC) scenarios from those records.

```mermaid
flowchart TD
    ZIP["Company ZIP on the reviewer's device"] --> Worker["Web Worker · Python via Pyodide"]
    Worker --> DB[("SQLite · documents, claims and materials")]
    DB --> Review["Reconcile evidence, flag conflicts and calculate RVC"]
    Review --> Snapshot["Save workspace snapshot in IndexedDB"]
    Snapshot --> Reader["Review sources and export a JSON or CSV dossier"]
```

GitHub Actions builds the public examples and browser runtime for GitHub Pages to
serve. The uploaded ZIP stays on the reviewer’s device. For privately hosted
reviews, FastAPI and Jinja2 serve the same Python pipeline’s records from a persistent
SQLite database. The Expo mobile app uses a React Native WebView to open the selected
workspace and the phone’s share sheet to hand off a dossier.

## Models and services used

| Task | Implementation |
| --- | --- |
| Extract claims | The default `MockLLM` extractor uses table parsers and text-matching rules. On a private deployment, an operator can opt into an OpenAI-compatible model and endpoint. That sends document text to the configured provider. Particulars checks proposed quotations against the source page before storing them. |
| Answer evidence questions | An on-device TF-IDF classifier matches a question to similar English, French or Spanish examples. The assistant builds its answer from the selected material’s records and cites the source passages. |
| Read scans | Optional browser OCR uses Tesseract.js with English, French and Spanish language data. The private Python pipeline can use RapidOCR with ONNX Runtime or a local Tesseract installation. |
| Translate source passages | The optional offline translation tool uses Argos OPUS-MT models to produce French–English reading copies in either direction. Citations retain the original wording. |

## Open a workspace

Drop a company ZIP anywhere on the homepage or select **Choose ZIP**. The browser
indexes the archive and asks which assembly to analyze if it finds several.
For scans, enable **Read scanned documents with OCR** before dropping the source ZIP.
English, French and Spanish text recognition runs on your device. The dashboard reports how many
candidate pages yielded text. In **Review flags**, expand **What’s in this count?**
for a breakdown of material issues and file checks across the ZIP. **File notes**
keeps informational observations available alongside the review queue.
**Download a sample ZIP** gives you Rivage’s fictional records to try the importer.
Participants can use the original Avonbrook event ZIP in the same file picker.
The organizer restricts redistribution of event data in the
[K-Dub Hacks rules](https://kdubhacks.com/rules).

**Origin by country** answers two buyer questions. **Reported origins** shows the
countries on current material records and identifies claims that need more evidence.
**Documented origins** shows what can be traced to the part. Expand a country to
inspect its materials, read the cited document passage and see what to request.
Both views count each distinct material in the current BOM once. The RVC worksheet
uses costs and its own calculation basis.

For a no-file demo, open [Bramhaven’s bracket](https://4onv.github.io/Particulars/workspaces/bramhaven/#tour) or
[Rivage Cycle Works’ 18 L pannier](https://4onv.github.io/Particulars/workspaces/rivage/#tour).
Opening a sample or importing a ZIP starts a short tour through that workspace’s own records.
Choose **Exit tour** at any point. Use **Workspace tour** on the dashboard to start it again.
Rivage keeps a French production table under a launch lot and stores supplier letters
in a separate archive. Open **Documents**, find `tableau-operations.csv`, and select
**Column mapping** to see how its headings become material records. In Rivage’s
workspace, ask about the shell or the woven strap. One has a supplier declaration
and the other still needs one.

Use the language menu in the upper right to choose **English** or **Français**.
The theme button beside it switches between light and dark mode. Both controls stay
within reach as you scroll. Particulars remembers your choices across pages and visits.

In Bramhaven, open **AI evidence assistant** and choose the rubber isolator pad.
Ask **“What paperwork are we waiting for?”** The assistant identifies Attachment A-1
and links to the invoice passage that mentions it. Try the steel sheet to compare two
conflicting origin statements. You can ask questions in English, French or Spanish. The assistant
classifies them on your device and builds its answer from the selected material’s
current record. Open a citation to inspect the original before making a decision.

On iPhone or Android, the Expo Go demo opens the same workspace and lets you share a reviewed
dossier through the phone’s share sheet. [Run the mobile demo](mobile/README.md).

![Particulars opening with the BRK-2200 dashboard on a silver iPhone 17 Pro Max](docs/particulars-intro.jpg)

## Try the missing attachment case

Pacifica’s invoice **PC-26-0091** lists rubber isolator pads for the bracket. The origin
field reads “see Attachment A-1.” The attachment is missing from the buyer’s files.

1. On the dashboard, select **Request missing evidence**. Read the invoice line and copy
   the supplier request. The draft names the attachment, invoice and material.
2. Select **Load sample reply**. Compare the material number with the supplier’s
   declaration and read the quoted origin statement. The reply awaits your review.
3. Select **Verify origin and update dossier**, then **Export updated dossier**.
   The material record and JSON download now cite the declaration. In this sample, verifying
   Canadian origin for the pads moves the conservative estimate from **87.51% to 91.02%**.

The two public examples use fictional documents. Each visitor can explore the decisions
independently. In the local workspace, you can record a supplier’s actual reply.

![Pacifica’s invoice beside the draft request for Attachment A-1](docs/particulars-evidence-request.jpg)

## Review an invoice

Choose **Review sample invoice** on the dashboard to check Boltamer’s fastener origin
statement. With the pads still unverified and the sample exchange rate of 1 CAD per
USD, approving the fastener claim moves the conservative regional value content
estimate from **87.51% to 92.25%**.

You can also mark the invoice **Needs supplier confirmation** and record a reviewer note
on your device. To compare an actual conflict in the sample, open **Review flags** and
choose **Compare conflicting sources** on the steel finding. Search the current flag list
by part number, filename, finding text or flag ID. Open either citation and use
**Next** or **Previous** (or the left and right arrow keys) to compare the original passages.
**Copy citation** copies the quoted wording, filename and page. **Close** returns you to the
same review. Choose **Full document** to see every linked finding and its review
status. **Back to flag #…** reopens the exact finding, including when the document
was opened in a separate tab.

In **Document vault**, search for a filename, folder or extracted reference. Try
`PO-26-0211` in Bramhaven to find the invoice carrying that purchase order.
After a flag decision, **Review next open flag** stays within the current search.

After contacting a supplier, open the evidence request, choose **Mark request sent**,
and record the sent and follow-up dates. **Supplier follow-ups** on the dashboard
shows whom to contact and when. Receiving the reply clears the reminder.

To compare supplier deliveries, choose **Compare replacement ZIP** on a saved workspace
and select the complete revised archive for the same product. Open a finding in either
version to see its sources. Both versions remain available on this device.
[Try the comparison with Rivage’s revised sample ZIP](https://4onv.github.io/Particulars/#compare-rivage).

Choose **Confirm issue** when the finding needs follow-up, or **Dismiss flag** if it
doesn’t apply. A confirmed issue can be marked fixed, and a closed flag can be reopened.
Open a flag and look under **Decision history** to see when it was confirmed, dismissed, fixed or reopened. The public examples and ZIP workspaces save decisions and their timestamps in the current browser. GitHub Pages does not collect a reviewer’s IP address. A private server can optionally record the connection address for its operator.

For an offline presentation in a supported browser, open **Export dossier** while connected
and select **Save demo for offline use**. Wait for the confirmation before disconnecting.

![The origin dashboard showing the bracket, scenario estimates and material evidence](docs/particulars-dashboard.jpg)

## Run the workspace

From the repository root, run the following with Python 3.10 or newer in a virtual environment.

```sh
cd kdub-cusma-tracker/cusma-tracker
python -m pip install -r requirements.txt
python -m app pipeline
python -m app serve
```

Open [the local dashboard](http://127.0.0.1:8000). The default configuration uses the
included synthetic vault and runs offline. Opening or refreshing the homepage starts
the intro. Select **Skip intro** or press Escape to go straight to the dashboard.

Choose **English**, **Français** or **Español** in the header. The setting also applies to the evidence assistant, review controls and supplier request drafts. Each source keeps
its original wording for review and dossier citations.

Use **On this device** to reopen a saved company and assembly, or select **Choose ZIP**
again for another. The browser workspace supports document and claim drilldowns, the multilingual assistant,
and dossier downloads. To edit claims or record an incoming supplier reply, run
the FastAPI reviewer against the same source database and regenerate the file.

The [tracker guide](kdub-cusma-tracker/cusma-tracker/README.md) covers configuration,
testing, evidence handling and limitations. Built for *Your Data, Working for You* at
[K-Dub Hacks 2026](https://kdubhacks.com/).

On the workspace chooser, drag the mounting bracket in any direction to inspect it.
The arrow keys turn it and Home restores the starting view.

The opening renders MajdyModels’ silver iPhone 17 Pro Max and the sample dashboard
in 3D on supported devices. [Download the adapted model](https://4onv.github.io/Particulars/static/images/iphone-17-pro-max.glb) ·
[Model credit and CC BY 4.0 license](kdub-cusma-tracker/cusma-tracker/app/static/images/iphone-17-pro-max-CREDITS.txt).

## What we'd do with more time

1. **Test reliability in a real purchasing department.** Pilot Particulars with a manufacturer and compare its findings with a coordinator’s review of the same supplier files. Measure missed conflicts, false alarms and time spent locating the supporting document.
2. **Help reviewers confirm Harmonized System (HS) codes.** Build on the existing suggested codes from configuration and supplier records. Show plausible alternatives, cite the relevant tariff entries and identify the product detail a reviewer needs to confirm the classification.
3. **Move the database online for shared company workspaces.** Let teammates review the same records concurrently in a hosted database. Give company admins control over membership and roles, restrict document access by company, and preserve a history of who changed each decision.
4. **Connect to a buyer’s AI through a Model Context Protocol (MCP) server.** Let an authorized buyer’s assistant ask which document supports a part’s origin and retrieve the exact citation and any outstanding flags. Limit responses to records that buyer has permission to see.
