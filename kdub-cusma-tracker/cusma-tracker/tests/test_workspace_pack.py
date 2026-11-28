import gzip
import json
from zipfile import ZipFile

import pytest

from app.workspace_pack import build_pack, unpack_vault
from app.browser_analysis import analyze_archive


@pytest.mark.parametrize("extension", ["zip", "particulars"])
def test_source_archive_yields_complete_browser_pack_and_local_dossier(tmp_path, extension):
    source = tmp_path / "sample.zip"
    with ZipFile(source, "w") as room:
        room.writestr("production/week7/parts.csv",
                      "assembly,component item,quantity,description\nSAMPLE-1,PART-A,2,Shell\n")
    output = tmp_path / f"sample-reviewed.{extension}"
    build_pack(output, archive=source, name="Assembly shop")
    if extension == "zip":
        result = analyze_archive(output)
        assert result["type"] == "done"
        pack = result["pack"]
    else:
        with gzip.open(output, "rt", encoding="utf-8") as packed:
            pack = json.load(packed)
    assert (pack["workspace"], pack["product"], pack["materials"], pack["documents"]) == ("Assembly shop", "SAMPLE-1", 1, 1)
    files = pack["files"]
    assert "input/PART-A/index.html" in files
    assert "country-breakdown" in files["index.html"]
    assert "parts.csv" in files["docs/index.html"]
    assert json.loads(files["downloads/particulars-dossier.json"])["inputs"][0]["component"] == "PART-A"


def test_source_archive_cannot_escape_the_local_vault(tmp_path):
    source = tmp_path / "unsafe.zip"
    with ZipFile(source, "w") as room:
        room.writestr("../outside.txt", "sample")
    with pytest.raises(ValueError, match="unsafe file path"):
        unpack_vault(source, tmp_path / "vault")
    assert not (tmp_path / "outside.txt").exists()
