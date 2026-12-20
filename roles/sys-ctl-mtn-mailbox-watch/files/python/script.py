"""Seed the mailbox of every account the moment the directory reports it, until stopped.

Args:
    --directory: the directory that holds the RBAC sync ``config.json`` and,
        under the applied mailbox layout, ``mailbox.json``.
    --retry-seconds: pause before the next attempt after the directory, the
        configuration or the mailbox layout was unavailable.

Output:
    Every mailbox address set, prefixed with ``[mailbox]``, and one
    ``[mailbox] WAITING`` line each time the reason to wait changes.
"""

import argparse
import json
import sys
import time
from pathlib import Path

from ldap_client import Connection, DirectoryError
from mailbox_seed import read_mailbox, watch_mailboxes

CONFIG_FILE = "config.json"
MAILBOX_FILE = "mailbox.json"


def watch_once(directory, connect):
    """Follow the directory once and return the reason it stopped.

    Args:
        directory: ``Path`` of the RBAC sync directory.
        connect: ``ldap_client.Connection`` or a stand-in.
    """
    try:
        config = json.loads((directory / CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return f"{CONFIG_FILE} is unreadable: {type(error).__name__}"
    ldap = config.get("ldap")
    if not ldap:
        return "no directory is deployed"
    if not (directory / MAILBOX_FILE).is_file():
        return "the mailbox layout is not applied"
    mailbox, readable = read_mailbox(directory / MAILBOX_FILE)
    if not readable:
        return f"{MAILBOX_FILE} is unreadable"
    try:
        listener = connect(ldap["uri"])
        try:
            writer = connect(ldap["uri"])
            try:
                watch_mailboxes(listener, writer, ldap, mailbox)
            finally:
                writer.close()
        finally:
            listener.close()
    except (DirectoryError, OSError) as error:
        return f"{type(error).__name__}: {error}"
    return "the directory ended the search"


def main(argv, connect=Connection, sleep=time.sleep):
    """Follow the directory again after every stop; never returns on its own.

    Args:
        argv: the command line arguments.
        connect: ``ldap_client.Connection`` or a stand-in.
        sleep: ``time.sleep`` or a stand-in.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--directory", required=True)
    parser.add_argument("--retry-seconds", type=float, default=5.0)
    options = parser.parse_args(argv)
    directory = Path(options.directory)
    reported = ""
    while True:
        reason = watch_once(directory, connect)
        if reason != reported:
            print(f"[mailbox] WAITING {reason}", flush=True)
            reported = reason
        sleep(options.retry_seconds)


if __name__ == "__main__":
    main(sys.argv[1:])
