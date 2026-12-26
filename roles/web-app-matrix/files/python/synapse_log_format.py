from __future__ import annotations

import logging
import re

HALF_LINE_BYTES = 8000
ACCOUNT_TEXTS = (
    "Attempted to login as ",
    "Failed password login for user ",
    "LDAP search returned ",
    "unknown 3pid identifier ",
)
SECRET = re.compile(
    r"(?<=input_value=).*"
    r"|(?<=registration_tokens/)[^\s'\"]+"
    r"|(?<=registration token: ).*"
    r"|(?<=Token already exists: ).*"
    r"|(?<=Error parsing auth header ).*"
    r"|(?<=Auth completed with creds: ).*",
    re.DOTALL,
)
WORD = re.compile(r"([^\s?]+)(\?\S*)?")
ACCOUNT_REQUEST = re.compile(
    r"/_synapse/admin/"
    r"|/_matrix/client/(api/)?\w+/(login|register|account/(password|deactivate))\b"
    r"|SynapseError: 401 "
)


def _without_query(word: re.Match[str]) -> str:
    """
    Args:
      word: a run of characters without spaces, with what follows its first "?".

    Returns:
      The run, without its query string when it is a path or a URL.
    """
    return word[1] if word[2] and "/" in word[1] else word[0]


class AccountRequests(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        """
        Args:
          record: log record of a request Synapse answered.

        Returns:
          Whether the request signs in, registers or administrates, was refused for its token, or went wrong.
        """
        return record.levelno >= logging.WARNING or bool(
            ACCOUNT_REQUEST.search(record.getMessage())
        )


class OneLineFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        """
        Args:
          record: log record, whose text a visitor may have chosen in part.

        Returns:
          One ASCII line without secrets, with line breaks and control characters escaped. A name is kept as it was
          typed, and of a line longer than two times HALF_LINE_BYTES only the start and the end are kept.
        """
        line = super().format(record)
        if not str(record.msg).startswith(ACCOUNT_TEXTS):
            line = WORD.sub(_without_query, SECRET.sub("[FILTERED]", line))
        line = line.encode("unicode_escape").decode("ascii")
        if len(line) > 2 * HALF_LINE_BYTES:
            line = f"{line[:HALF_LINE_BYTES]}...{line[-HALF_LINE_BYTES:]}"
        return line
