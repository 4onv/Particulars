# Particulars

Particulars helps a small manufacturer answer a buyer’s question about where a part
comes from. A reviewer can open a bracket’s bill of materials, inspect the exact
line on a supplier invoice, record an origin decision and export the updated evidence.

[Open the public Particulars demo](https://4onv.github.io/Particulars/). Select
**Review sample invoice** to inspect the fastener supplier’s origin statement.
Approve or reject it to see the dashboard, worksheet and downloads reflect that choice.
Anyone can explore the fictional vault independently.

![The Particulars opening sequence with the live product on a rotating phone](docs/particulars-intro.gif)

## Run the workspace

From the repository root, run the following with Python 3.10 or newer in a virtual environment.

```sh
cd kdub-cusma-tracker/cusma-tracker
python -m pip install -r requirements.txt
python -m app pipeline
python -m app serve
```

Open [the local dashboard](http://127.0.0.1:8000). The default configuration uses the
included synthetic vault and runs offline. **Replay intro** shows the opening again.

![The origin dashboard showing the bracket, scenario estimates and material evidence](docs/particulars-dashboard.jpg)

For a short walkthrough, open **Material inputs**, expand the **fastener kit**, and follow
**Review evidence** to the Boltamer invoice. Approve the origin claim to see the
estimate change, then export the dossier. The app labels the assumed exchange rate.

The [tracker guide](kdub-cusma-tracker/cusma-tracker/README.md) covers configuration,
testing, evidence handling and limitations. Built for *Your Data, Working for You* at
[K-Dub Hacks 2026](https://kdubhacks.com/).
