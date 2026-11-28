"""Unpack regular files from an evidence ZIP into a new scratch vault."""
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
from zipfile import ZipFile


SNAPSHOT_ENTRY = "particulars-workspace.json"


def unpack_vault(archive: Path, vault: Path):
    """Only write regular files beneath this temporary vault, on Windows or POSIX."""
    with ZipFile(archive) as room:
        for entry in room.infolist():
            path = PurePosixPath(entry.filename.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or any(
                    ":" in part or PureWindowsPath(part).is_reserved() or part.rstrip(" .") != part
                    for part in path.parts):
                raise ValueError("The source archive contains an unsafe file path.")
            if entry.is_dir() or "__MACOSX" in path.parts:
                continue
            dest = vault.joinpath(*path.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with room.open(entry) as source, dest.open("xb") as saved:
                shutil.copyfileobj(source, saved)
