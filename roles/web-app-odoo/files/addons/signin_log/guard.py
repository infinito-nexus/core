import json
import logging
import numbers
import re
import traceback
import unicodedata
from collections.abc import Mapping

_NOT_PRINTABLE = re.compile(r"[^ -~]")
_PLAIN = re.compile(r"[!#-\[\]-~]+")
_WHOLE_ESCAPES = re.compile(r"(?:[^\\]|\\u[0-9a-f]{4}|\\[^u])*")
_INDENT = "    "


def _escape(text):
    return json.dumps(text)[1:-1]


def _clip(text, limit):
    if len(text) <= limit:
        return text
    return _WHOLE_ESCAPES.match(text[:limit]).group()


def visible(text):
    """
    Args:
        text: any text.

    Returns:
        the text without what a database or a directory skips when it compares
        names: control characters, marks and repeated spaces.
    """
    skipped = {
        ord(char): None for char in set(text) if unicodedata.category(char)[0] in "CM"
    }
    return " ".join(text.translate(skipped).split())


def one_line(text, limit):
    """
    Args:
        text: any text.
        limit: the most bytes the result may hold.

    Returns:
        the text as one line of printable ASCII.
    """
    escaped = _NOT_PRINTABLE.sub(lambda found: _escape(found.group()), text[:limit])
    return _clip(escaped, limit)


def indented(text, limit, max_lines):
    """
    Args:
        text: a traceback or a stack.
        limit: the most bytes one line may hold.
        max_lines: the most lines the result may hold.

    Returns:
        the first lines of the text, indented and as printable ASCII.
    """
    lines = text.split("\n", max_lines)[:max_lines]
    return "\n".join(_INDENT + one_line(line, limit) for line in lines)


def failure(error):
    """
    Args:
        error: an exception the sign-in log raised.

    Returns:
        its class and its place, without its message.
    """
    place = traceback.extract_tb(error.__traceback__)[-1]
    return (
        f"the sign-in log failed: {type(error).__name__} "
        f"in {place.name}, line {place.lineno}"
    )


class Field:
    """
    Args:
        value: the value the log call passed.
        limit: the most bytes the escaped value may hold.
    """

    def __init__(self, value, limit):
        self.value = value
        self.limit = limit

    def _quoted(self, text):
        if len(text) > self.limit or len(_escape(text)) > self.limit:
            text = visible(text)
        return f'"{_clip(_escape(text[: self.limit]), self.limit)}"'

    def __str__(self):
        text = str(self.value)
        if _PLAIN.fullmatch(text):
            return text[: self.limit]
        return self._quoted(text)

    def __repr__(self):
        value = self.value
        return self._quoted(value if isinstance(value, str) else repr(value))


class LineGuard(logging.Filter):
    """
    Args:
        limit: the most bytes the message of a line may hold.
        traceback_lines: the most lines a traceback may hold.
        address: callable returning the address of the visitor, None outside
            a request.
    """

    def __init__(self, limit, traceback_lines, address):
        super().__init__()
        self.limit = limit
        self.traceback_lines = traceback_lines
        self.address = address

    def _message(self, record):
        template = str(record.msg)
        if not record.args:
            return template
        share = self.limit // (len(record.args) + 1)

        def guarded(value):
            return value if isinstance(value, numbers.Number) else Field(value, share)

        if isinstance(record.args, Mapping):
            values = {name: guarded(value) for name, value in record.args.items()}
        else:
            values = tuple(guarded(value) for value in record.args)
        try:
            return template % values
        except Exception:
            return template

    def filter(self, record):
        try:
            self._guard(record)
        except Exception as error:
            record.msg = failure(error)
            record.dbname = "unknown"
            record.args = record.exc_info = record.exc_text = record.stack_info = None
        return True

    def _guard(self, record):
        address = self.address()
        suffix = f' address="{address}"' if address else ""
        message = one_line(self._message(record), self.limit - len(suffix))
        record.msg = message + suffix
        record.args = None
        record.dbname = str(Field(getattr(record, "dbname", None), self.limit))
        if record.exc_info:
            trace = logging.Formatter().formatException(record.exc_info)
            record.exc_text = indented(trace, self.limit, self.traceback_lines)
        if record.stack_info:
            record.stack_info = indented(
                record.stack_info, self.limit, self.traceback_lines
            )
