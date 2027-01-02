"""Admit the platform's e-mail TLD and keep request secrets out of the gateway's log.

Exception: LiteLLM builds the SSO identity as fastapi-sso's ``OpenID``, whose
``email`` is a pydantic ``EmailStr``. email-validator rejects every address on
a special-use TLD such as ``test``, so on a platform served under one each SSO
callback dies with a ``ValidationError`` and a bare 500 before the group check.
``SPECIAL_USE_DOMAIN_NAMES`` is part of email-validator's public API for this.
Python imports this module at interpreter start because the gateway's
``PYTHONPATH`` names the directory it is mounted in.

Environment:
    LITELLM_EMAIL_TLD: TLD of the platform's user addresses; unset disables it.
    LITELLM_LOG_REQUEST_LENGTH: characters kept of one text of a request line.
"""

from __future__ import annotations

import json
import logging
import os
from bisect import bisect_right
from functools import partial
from typing import override

REQUEST_LOGGERS = ("uvicorn.access", "uvicorn.error")
ROUND_BRACKETS = str.maketrans("{}", "()")
CUT = "..."
MESSAGE_BYTES = 6 * 1024
TRACE_BYTES = 8 * 1024


def escaped(text: str) -> int:
    """
    Returns:
        the bytes the text takes in a line of JSON.
    """
    return len(json.dumps(text)) - 2


def end_of(text: str, room: int) -> str:
    """
    Args:
        text: a text of a log line.
        room: the bytes it may take there.

    Returns:
        the longest end of the text that fits.
    """
    lengths = range(1, min(len(text), room) + 1)
    kept = bisect_right(
        lengths, room, key=lambda length: escaped(text[len(text) - length :])
    )
    return text[len(text) - kept :]


def ends_of(text: str, room: int) -> str:
    """
    Args:
        text: a text of a log line.
        room: the bytes it may take there.

    Returns:
        the text; of one that does not fit its start and its end around three dots.
    """
    if escaped(text) <= room:
        return text
    half = (room - len(CUT)) // 2
    return f"{end_of(text[::-1], half)[::-1]}{CUT}{end_of(text, half)}"


class FlatRecord(logging.LogRecord):
    @override
    def getMessage(self) -> str:
        """
        Returns:
            the message without braces, whose content LiteLLM's ``JsonFormatter``
            would write as fields of their own. It is cut to its share of a line
            once LiteLLM has redacted it, which clears the arguments; an earlier
            cut could leave half a secret that no pattern matches.
        """
        message = super().getMessage().translate(ROUND_BRACKETS)
        return message if self.args is not None else ends_of(message, MESSAGE_BYTES)

    @override
    def __setattr__(self, name: str, value: object) -> None:
        """
        Args:
            name: the attribute; LiteLLM sets ``exc_text`` to the redacted stack trace.
            value: its value; a stack trace keeps its end, where the cause stands.
        """
        is_trace = name == "exc_text" and isinstance(value, str)
        super().__setattr__(name, end_of(value, TRACE_BYTES) if is_trace else value)


def admit(tld: str) -> None:
    """Drop one TLD from email-validator's special-use rejection list.

    Args:
        tld: the TLD to admit; empty admits nothing.
    """
    if not tld:
        return
    import email_validator

    email_validator.SPECIAL_USE_DOMAIN_NAMES[:] = [
        name for name in email_validator.SPECIAL_USE_DOMAIN_NAMES if name != tld
    ]


def keep_request_line(limit: int, record: logging.LogRecord) -> bool:
    """
    Args:
        limit: characters kept of one text of the request.
        record: a uvicorn record; its texts lose the query string and are cut.

    Returns:
        False for a debug record, which would write request headers and cookies.
    """
    if isinstance(record.args, tuple):
        record.args = tuple(
            arg.partition("?")[0][:limit] if isinstance(arg, str) else arg
            for arg in record.args
        )
    return record.levelno >= logging.INFO


admit(os.environ.get("LITELLM_EMAIL_TLD", "").strip().lower())
logging.setLogRecordFactory(FlatRecord)
for request_logger in REQUEST_LOGGERS:
    logging.getLogger(request_logger).addFilter(
        partial(keep_request_line, int(os.environ["LITELLM_LOG_REQUEST_LENGTH"]))
    )
