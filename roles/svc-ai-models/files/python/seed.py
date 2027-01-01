"""
Args:
    ROOT: the volume, mounted at the path the app reads it under.
    models.json: beside this file; the records of the service under
        ``artefacts``, the seconds a download may stall under ``timeout``.
"""

from __future__ import annotations

import json
import re
import sys
from functools import partial
from pathlib import Path

from artefact_store import ArtefactError, download, store

STORED = re.compile(r"([0-9a-f]{64})|\.[0-9a-f]{64}\.part")


def prune(root: Path, kept: set[str]) -> None:
    """
    Args:
        root: the volume.
        kept: the digests the service still reads.
    """
    for entry in list(root.iterdir()):
        found = STORED.fullmatch(entry.name)
        if found and found[1] not in kept:
            entry.unlink()


def main() -> None:
    root = Path(sys.argv[1])
    wanted = json.loads(Path(__file__).with_name("models.json").read_text())
    artefacts = wanted["artefacts"]
    prune(root, {artefact["sha256"] for artefact in artefacts})
    try:
        outcome = store(
            root,
            artefacts,
            partial(download, timeout=int(wanted["timeout"])),
            full=True,
        )
    except ArtefactError as exc:
        sys.exit(str(exc))
    print(json.dumps(outcome))


if __name__ == "__main__":
    main()
