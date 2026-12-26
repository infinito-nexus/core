"""Hermes plugin that prints the access log of the API server to stdout."""

from __future__ import annotations

import copy
import json
import logging
import re
import sys

from agent.redact import RedactingFormatter

ACCESS_LOGGER = "aiohttp.access"
API_LOGGER = "gateway.platforms.api_server"
REQUEST_QUERY = re.compile(r"[?#]\S*")
AUDIT_FIELD = re.compile(r"""\b(\w+)=(['"])((?:\\.|(?!\2)[^\\])*)\2""")
FIELD_LIMIT = 2000


def without_query(url: str) -> str:
    return re.split(r"[?#]", url, maxsplit=1)[0]


def quoted(value: str) -> str:
    """Quote what a client sent, cut so that a whole line stays below 8 KiB.

    Args:
        value: the raw text, of which quoting makes up to twelve times as much.
    """
    value = value[:FIELD_LIMIT]
    while len(text := json.dumps(value)) > FIELD_LIMIT:
        value = value[: len(value) // 2]
    return text


def cut_path(field: re.Match) -> str:
    name, quote, value = field.groups()
    if name != "path":
        return field[0]
    return f"{name}={quote}{without_query(value)}{quote}"


class AccessFormatter(RedactingFormatter):
    """Format an aiohttp access record without any query string.

    Args:
        record: the record of a request, or the one aiohttp writes when it
            fails to build a line, which has no request fields.
    """

    def format(self, record: logging.LogRecord) -> str:
        if not hasattr(record, "first_request_line"):
            return REQUEST_QUERY.sub("", super().format(record))
        request, referer, agent = map(
            quoted,
            (
                REQUEST_QUERY.sub("", record.first_request_line),
                without_query(record.request_header["Referer"]),
                record.request_header["User-Agent"],
            ),
        )
        line = copy.copy(record)
        line.msg = (
            f"{record.remote_address} - - {record.request_start_time} {request} "
            f"{record.response_status} {record.response_size} {referer} {agent}"
        )
        return super().format(line)


def cut_refused_query(record: logging.LogRecord) -> bool:
    """Cut query string and length of a refused request, let every record pass.

    Args:
        record: a record of the API server, whose arguments may name a path.
    """
    if isinstance(record.args, tuple):
        record.args = tuple(
            AUDIT_FIELD.sub(cut_path, value)[:FIELD_LIMIT]
            if isinstance(value, str)
            else value
            for value in record.args
        )
    return True


def register(_context: object) -> None:
    """Send the access log to stdout; Hermes may call this more than once.

    Args:
        _context: the plugin context of Hermes, which this plugin does not use.
    """
    logging.getLogger(API_LOGGER).addFilter(cut_refused_query)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(AccessFormatter())
    logger = logging.getLogger(ACCESS_LOGGER)
    logger.handlers = [handler]
    logger.propagate = False
