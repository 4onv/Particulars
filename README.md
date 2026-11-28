# Particulars

Particulars helps a small manufacturer answer a buyer’s question about where a part
comes from. A reviewer can open a bracket’s bill of materials, inspect the exact
line on a supplier invoice, record an origin decision and export the updated evidence.

[Open the public Particulars demo](https://4onv.github.io/Particulars/). Select
**Review sample invoice** to inspect the fastener supplier’s origin statement.
Approve or reject it to see the dashboard, worksheet and downloads reflect that choice.
Anyone can explore the fictional vault independently.

![Particulars opening with the BRK-2200 dashboard on a silver iPhone 17 Pro Max](docs/particulars-intro.jpg)

The opening uses an [iPhone 17 Pro Max model by MajdyModels](https://sketchfab.com/3d-models/iphone-17-pro-max-87fc1df741384124a8ce0226d2b2058d),
adapted with a silver finish and the sample dashboard. A rendered turntable plays one rotation.
[Download the adapted 3D model](https://4onv.github.io/Particulars/static/images/iphone-17-pro-max.glb) ·
[Model credit and CC BY 4.0 license](kdub-cusma-tracker/cusma-tracker/app/static/images/iphone-17-pro-max-CREDITS.txt).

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

![The origin dashboard showing the bracket, scenario estimates and material evidence](docs/particulars-dashboard.jpg)

For a short walkthrough, open **Material inputs**, expand the **fastener kit**, and follow
**Review evidence** to the Boltamer invoice. Approve the origin claim to see the
estimate change, then export the dossier. The app labels the assumed exchange rate.

The [tracker guide](kdub-cusma-tracker/cusma-tracker/README.md) covers configuration,
testing, evidence handling and limitations. Built for *Your Data, Working for You* at
[K-Dub Hacks 2026](https://kdubhacks.com/).
