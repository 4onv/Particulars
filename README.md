# Particulars

**Where do the parts in this bracket come from, and can you show me the evidence?**
Particulars helps a purchasing coordinator at a Canadian manufacturer answer that buyer question.
The workspace ties each material in the BRK-2200 bracket to a source document, a
review decision and a regional value content estimate.

[Open Particulars on GitHub Pages](https://4onv.github.io/Particulars/)

Use the company menu to switch from Bramhaven’s bracket to
[Rivage Cycle Works’ 18 L pannier](https://4onv.github.io/Particulars/workspaces/rivage/).
Rivage keeps a French production table under a launch lot and stores supplier letters
in a separate archive. Open **Documents**, find `tableau-operations.csv`, and select
**Column mapping** to see how its headings become material records. In Rivage’s
workspace, ask about the shell or the woven strap. One has a supplier declaration
and the other still needs one.

Use the language menu in the upper right to choose **English** or **Français**.
The theme button beside it switches between light and dark mode. Both controls stay
within reach as you scroll. Particulars remembers your choices across pages and visits.

From the dashboard, open **AI evidence assistant** and choose the rubber isolator pad.
Ask **“What paperwork are we waiting for?”** The assistant identifies Attachment A-1
and links to the invoice passage that mentions it. Try the steel sheet to compare two
conflicting origin statements. Questions can be in English or French. The assistant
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

The public demo uses fictional documents. Each visitor can explore the decisions
independently. In the local workspace, you can record a supplier’s actual reply.

![Pacifica’s invoice beside the draft request for Attachment A-1](docs/particulars-evidence-request.jpg)

## Review an invoice

Choose **Review sample invoice** on the dashboard to check Boltamer’s fastener origin
statement. With the pads still unverified and the sample exchange rate of 1 CAD per
USD, approving the fastener claim moves the conservative regional value content
estimate from **87.51% to 92.25%**.

You can also mark the invoice **Needs supplier confirmation** and record a reviewer note
on your device. To compare an actual conflict in the sample, open **Review flags** and
choose **Compare conflicting sources** on the steel finding. Each excerpt opens its source.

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

The language setting changes how you read supplier evidence. Each source keeps
its original wording for review and dossier citations.

The organizer-provided archive belongs in a separate private workspace. Keep its source
files, configuration, database and exports outside this repository. With a private
configuration, run `python -m app --config PATH_TO_CONFIG pipeline` followed by
`python -m app --config PATH_TO_CONFIG serve`. The Pages build always uses the included
fictional vault.

The [tracker guide](kdub-cusma-tracker/cusma-tracker/README.md) covers configuration,
testing, evidence handling and limitations. Built for *Your Data, Working for You* at
[K-Dub Hacks 2026](https://kdubhacks.com/).

The opening features MajdyModels’ iPhone 17 Pro Max with a silver finish and the
sample dashboard. [Download the adapted model](https://4onv.github.io/Particulars/static/images/iphone-17-pro-max.glb) ·
[Model credit and CC BY 4.0 license](kdub-cusma-tracker/cusma-tracker/app/static/images/iphone-17-pro-max-CREDITS.txt).
