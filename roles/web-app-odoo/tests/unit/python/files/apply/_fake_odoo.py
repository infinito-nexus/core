from __future__ import annotations

import base64
from types import SimpleNamespace

DEFAULT_LOGO = b"\x89PNG upstream logo"
DEFAULT_FAVICON = b"\x00\x00\x01\x00 upstream favicon"
ICON_PREFIX = b"ICO:"


class BinaryValue:
    def __init__(self, data: bytes):
        self.content = bytes(data)

    def __bool__(self) -> bool:
        return bool(self.content)

    def __bytes__(self) -> bytes:
        return self.content

    def __buffer__(self, flags: int) -> memoryview:
        return memoryview(self.content)


class Odoo19:
    @staticmethod
    def to_record(field: str, data: bytes):
        if field == "raw":
            return data
        return base64.b64encode(data) if data else False

    @staticmethod
    def from_write(field: str, value) -> bytes:
        if isinstance(value, str):
            return base64.b64decode(value, validate=True)
        if field == "raw":
            return bytes(value)
        return base64.b64decode(value, validate=True)

    @staticmethod
    def default(data: bytes):
        return base64.b64encode(data)


class Odoo20:
    @staticmethod
    def to_record(field: str, data: bytes):
        return BinaryValue(data)

    @staticmethod
    def from_write(field: str, value) -> bytes:
        if isinstance(value, BinaryValue):
            return value.content
        if isinstance(value, str):
            return base64.b64decode(value, validate=True)
        if isinstance(value, bytes) and field == "raw":
            return value
        raise TypeError(f"{field}: use BinaryValue instead of {type(value).__name__}")

    @staticmethod
    def default(data: bytes):
        return BinaryValue(data)


BINARY = {
    "website": {"logo", "favicon"},
    "ir.attachment": {"raw"},
}


class Model:
    def __init__(self, env: Env, name: str):
        self.env = env
        self.name = name
        self.rows: list[dict] = []
        self.next_id = 1

    def is_binary(self, field: str) -> bool:
        return field in BINARY.get(self.name, ())


class Records:
    def __init__(self, model: Model, rows: list[dict]):
        object.__setattr__(self, "_model", model)
        object.__setattr__(self, "_rows", rows)

    @property
    def _name(self) -> str:
        return self._model.name

    @property
    def _fields(self) -> dict:
        return _FieldTypes(self._model)

    def __bool__(self) -> bool:
        return bool(self._rows)

    def __len__(self) -> int:
        return len(self._rows)

    def __iter__(self):
        return (Records(self._model, [row]) for row in self._rows)

    def __getitem__(self, key):
        if isinstance(key, slice):
            return Records(self._model, self._rows[key])
        row = self._rows[0] if self._rows else {}
        if self._model.is_binary(key):
            return self._model.env.flavour.to_record(key, row.get(key, b""))
        return row.get(key, False)

    def __setitem__(self, key, value) -> None:
        if self._model.is_binary(key):
            value = self._model.env.flavour.from_write(key, value)
            if self._name == "website" and key == "favicon" and value:
                value = ICON_PREFIX + value
        for row in self._rows:
            row[key] = value

    def __getattr__(self, name: str):
        method = self._model.env.methods.get((self._model.name, name))
        if method is not None:
            return method
        return self[name]

    def __setattr__(self, name: str, value) -> None:
        self[name] = value

    def __sub__(self, other: Records) -> Records:
        drop = [id(row) for row in other._rows]
        return Records(self._model, [row for row in self._rows if id(row) not in drop])

    def sudo(self) -> Records:
        return self

    def with_context(self, **_context) -> Records:
        return self

    def browse(self) -> Records:
        return Records(self._model, [])

    def filtered(self, predicate) -> Records:
        return Records(
            self._model,
            [row for row in self._rows if predicate(Records(self._model, [row]))],
        )

    def search(self, domain, limit=None, order=None) -> Records:
        rows = [row for row in self._model.rows if _matches(self, row, domain)]
        return Records(self._model, rows[:limit] if limit else rows)

    def create(self, values: dict) -> Records:
        row = {"id": self._model.next_id, "active": True}
        self._model.next_id += 1
        self._model.rows.append(row)
        record = Records(self._model, [row])
        for key, value in values.items():
            record[key] = value
        return record

    def unlink(self) -> None:
        drop = [id(row) for row in self._rows]
        self._model.rows[:] = [row for row in self._model.rows if id(row) not in drop]

    def flush_recordset(self) -> None:
        pass

    def invalidate_recordset(self) -> None:
        pass


class _FieldTypes:
    def __init__(self, model: Model):
        self._model = model

    def __getitem__(self, field: str) -> SimpleNamespace:
        return SimpleNamespace(
            type="binary" if self._model.is_binary(field) else "char"
        )


def _matches(records: Records, row: dict, domain) -> bool:
    record = Records(records._model, [row])
    return all(record[field] == value for field, operator, value in domain)


class Env:
    """Odoo ``env`` over in-memory models.

    Args:
        flavour: ``Odoo19`` or ``Odoo20``, the binary field contract.
        website: whether the website app is installed.
    """

    def __init__(self, flavour, website: bool = True):
        self.flavour = flavour
        self.methods = {
            ("website", "_default_logo"): lambda: flavour.default(DEFAULT_LOGO),
            ("website", "_default_favicon"): lambda: flavour.default(DEFAULT_FAVICON),
        }
        self.models = {
            name: Model(self, name)
            for name in (
                "ir.config_parameter",
                "ir.attachment",
                "ir.asset",
                "ir.ui.view",
            )
        }
        if website:
            self.models["website"] = Model(self, "website")
            self["website"].create({"name": "My Website"})
            self.website_row()["logo"] = DEFAULT_LOGO
            self.website_row()["favicon"] = DEFAULT_FAVICON
        self.cr = SimpleNamespace(commit=lambda: None)

    def __getitem__(self, name: str) -> Records:
        return Records(self.models[name], [])

    def __contains__(self, name: str) -> bool:
        return name in self.models

    def ref(self, xmlid: str) -> SimpleNamespace:
        return SimpleNamespace(id=1)

    def website_row(self) -> dict:
        return self.models["website"].rows[0]
