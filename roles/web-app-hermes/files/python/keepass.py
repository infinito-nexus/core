from __future__ import annotations

import subprocess

HIDDEN_ATTRIBUTES = ("Password",)


def subprocess_runner(argv: list, stdin: str) -> tuple[int, str, str]:
    """Args:
        argv: the command line.
        stdin: its standard input.

    Returns:
        Exit code, standard output and standard error.
    """
    result = subprocess.run(
        argv, input=stdin, capture_output=True, text=True, check=False
    )
    return result.returncode, result.stdout, result.stderr


def fields(text: str) -> dict:
    """Args:
        text: the output of ``keepassxc-cli show``.

    Returns:
        The entry's attributes without the hidden ones.
    """
    shown = {}
    for line in text.splitlines():
        name, separator, value = line.partition(": ")
        if separator and name not in HIDDEN_ATTRIBUTES:
            shown[name] = value
    return shown


def changes(username: str, url: str, notes: str) -> list:
    """Args:
        username: a new user name, empty to keep it.
        url: a new URL, empty to keep it.
        notes: new notes, empty to keep them.

    Returns:
        The ``keepassxc-cli`` options that set the non-empty ones.
    """
    return (
        (["-u", username] if username else [])
        + (["--url", url] if url else [])
        + (["--notes", notes] if notes else [])
    )
