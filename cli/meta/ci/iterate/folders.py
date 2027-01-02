"""The shell variables that hold a folder of the repository, and the files
their uses name.

``code="${src}/roles/web-app-x/files/python"`` holds a folder. Below it,
``python3 "${code}/jobs/run.py"`` names one file, while
``PYTHONPATH="${code}/jobs"`` and ``"${code}/jobs/${job}.py"`` name every file
that lies right in ``jobs``.
"""

from __future__ import annotations

import re
from typing import NamedTuple

_SEGMENT = r"[\w.-]+"
_ANCHOR = r"[^\n]*?(?:\}|\$\w+|\.\.)/(?!\.\./)"
_ASSIGNED = re.compile(
    r"^[ \t]*(?:(?:export|local|readonly)[ \t]+)?(\w+)=[\"']?"
    rf"(?:{_ANCHOR}({_SEGMENT}(?:/{_SEGMENT})*)|({_SEGMENT}(?:/{_SEGMENT})+))"
    r"/?[\"']?[ \t]*$",
    re.MULTILINE,
)


class Held(NamedTuple):
    """One variable that holds a folder.

    Attributes:
        name: the variable.
        folder: the folder, relative to the repository.
    """

    name: str
    folder: str


def held(text: str) -> tuple[Held, ...]:
    """Return the variables *text* assigns a path to.

    Args:
        text: a file that may assign shell variables. The path counts from
            the last variable or ``..`` before it, or from its start when it
            has two segments at least.
    """
    return tuple(
        Held(name, anchored or bare) for name, anchored, bare in _ASSIGNED.findall(text)
    )


def use_naming(text: str, variables: tuple[Held, ...], rel: str) -> str:
    """Return the first use of a variable in *text* that names *rel*, empty
    when none does.

    Args:
        text: the file that uses the variables.
        variables: what :func:`held` found for it.
        rel: repository-relative POSIX path of the named file.
    """
    parent, _, file = rel.rpartition("/")
    for name, folder in variables:
        if not f"{parent}/".startswith(f"{folder}/"):
            continue
        below = re.escape(parent[len(folder) :])
        match = re.search(
            rf"\$(?:\{{{name}\}}|{name}(?!\w)){below}"
            rf"(?:/{re.escape(file)}(?![\w./-])|(?!/?[\w.-]))",
            text,
        )
        if match:
            return match.group(0)
    return ""
