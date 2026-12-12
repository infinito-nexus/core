from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ansible.errors import AnsibleFilterError

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def s1_model_artefacts(records: Iterable[Mapping], repo: str) -> list[Mapping]:
    """Args:
        records: the role's artefact records, as ``lookup('cache_artefacts')``
            answers them.
        repo: the Hub repository id the flavor loads its model from.

    Returns:
        The records pinned under that repository, so a flavor seeds and
        requires only its own model.
    """
    prefix = f"/{repo}/resolve/"
    return [
        record
        for record in records
        if urlsplit(record["upstream"]).path.startswith(prefix)
    ]


def s1_laya_checkpoints(
    records: Iterable[Mapping], checkpoints: Iterable[Mapping], store: str
) -> dict[str, dict]:
    """Args:
        records: the artefact records of the laya bundle repository.
        checkpoints: ``services.s1.laya.checkpoints``, each a ``name`` and
            the ``subfolder`` of the bundle it loads, empty for the root.
        store: the path the model store is mounted at.

    Returns:
        ``sources``: name to the checkpoint directory in the store, as
        ``LAYA_EXTRA_MODELS`` re-points a bundled checkpoint; ``digests``:
        name to ``{path inside that directory: sha256}``, as a model-keyed
        ``LAYA_SHA256_DIGESTS`` pins it.

    Raises:
        AnsibleFilterError: a record lies under no checkpoint, or the records
            span more than one tree.
    """
    by_subfolder = {entry["subfolder"] or "": entry["name"] for entry in checkpoints}
    roots = {record["root"] for record in records}
    if len(roots) > 1:
        raise AnsibleFilterError(f"laya artefacts span several trees: {sorted(roots)}")
    sources: dict[str, str] = {}
    digests: dict[str, dict[str, str]] = {name: {} for name in by_subfolder.values()}
    for root in roots:
        for subfolder, name in by_subfolder.items():
            sources[name] = str(PurePosixPath(store, root, subfolder))
    for record in records:
        path = PurePosixPath(record["tree"]).relative_to(record["root"])
        subfolder = path.parts[0] if path.parts[0] in by_subfolder else ""
        if subfolder not in by_subfolder:
            raise AnsibleFilterError(
                f"laya artefact {record['name']} lies under no checkpoint"
            )
        inside = path.relative_to(subfolder) if subfolder else path
        digests[by_subfolder[subfolder]][str(inside)] = record["sha256"]
    return {"sources": sources, "digests": digests}


class FilterModule:
    def filters(self):
        return {
            "s1_laya_checkpoints": s1_laya_checkpoints,
            "s1_model_artefacts": s1_model_artefacts,
        }
