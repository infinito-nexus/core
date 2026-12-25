from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

INIT_VARS_HOOK = "INIT_VARS_EXTRA"
_REFERENCE = re.compile(r"\$\{\{\s*matrix\.(\w+)\s*\}\}")


def include_rows(job: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return the ``include`` rows of a job, one empty row when it has none.

    Args:
        job: one parsed job of a workflow.
    """
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    return list(matrix.get("include") or [{}])


def render(text: str, row: Mapping[str, Any]) -> str:
    """Return ``text`` with every ``${{ matrix.<key> }}`` filled in from a row.

    Args:
        text: a value of the job that may refer to the matrix.
        row: one row of :func:`include_rows`; a key it lacks raises ``KeyError``.
    """
    return _REFERENCE.sub(lambda match: str(row[match[1]]), text)


def init_vars(job: Mapping[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
    """Return the ``INIT_VARS_EXTRA`` of a job as one row deploys with it.

    Args:
        job: one parsed job of a workflow.
        row: one row of :func:`include_rows`.

    Returns:
        The inventory vars, none when the job sets no ``INIT_VARS_EXTRA``.
    """
    fragment = (job.get("env") or {}).get(INIT_VARS_HOOK) or ""
    return json.loads(f"{{{render(fragment, row)}}}")
