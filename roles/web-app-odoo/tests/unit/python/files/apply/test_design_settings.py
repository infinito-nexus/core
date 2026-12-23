from __future__ import annotations

import base64
import io
import json
import runpy
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from types import ModuleType
from unittest.mock import patch

from . import PROJECT_ROOT
from ._fake_odoo import (
    DEFAULT_FAVICON,
    DEFAULT_LOGO,
    ICON_PREFIX,
    Env,
    Odoo19,
    Odoo20,
)

SCRIPT_PATH = PROJECT_ROOT / "roles/web-app-odoo/files/python/apply/design_settings.py"
LOGO = b"\x89PNG design logo"
FAVICON = b"\x89PNG design favicon"
BACKEND_CSS = "body { color: teal; }"


def _lxml() -> dict[str, ModuleType]:
    lxml = ModuleType("lxml")
    lxml.etree = ET
    return {"lxml": lxml, "lxml.etree": ET}


def _run(env: Env, logo: bytes = LOGO, favicon: bytes = FAVICON) -> str:
    payload = {
        "title": "Acme ERP",
        "logo": base64.b64encode(logo).decode(),
        "favicon": base64.b64encode(favicon).decode(),
        "themes": {"web.assets_backend": BACKEND_CSS},
    }
    out = io.StringIO()
    with patch.dict("sys.modules", _lxml()), redirect_stdout(out):
        runpy.run_path(
            str(SCRIPT_PATH),
            init_globals={
                "env": env,
                "DESIGN_PAYLOAD": base64.b64encode(json.dumps(payload).encode()),
            },
        )
    return out.getvalue().strip()


class TestDesignSettings(unittest.TestCase):
    def test_fresh_website_takes_the_design_logo_and_favicon(self) -> None:
        for flavour in (Odoo19, Odoo20):
            with self.subTest(flavour=flavour.__name__):
                env = Env(flavour)
                self.assertEqual(_run(env), "DESIGN_CHANGED")
                self.assertEqual(env.website_row()["logo"], LOGO)
                self.assertEqual(env.website_row()["favicon"], ICON_PREFIX + FAVICON)
                self.assertEqual(env.website_row()["name"], "Acme ERP")

    def test_second_run_reports_unchanged(self) -> None:
        for flavour in (Odoo19, Odoo20):
            with self.subTest(flavour=flavour.__name__):
                env = Env(flavour)
                _run(env)
                attachments = list(env.models["ir.attachment"].rows)
                assets = list(env.models["ir.asset"].rows)
                self.assertEqual(_run(env), "DESIGN_UNCHANGED")
                self.assertEqual(env.models["ir.attachment"].rows, attachments)
                self.assertEqual(env.models["ir.asset"].rows, assets)

    def test_design_without_logo_restores_the_upstream_default(self) -> None:
        for flavour in (Odoo19, Odoo20):
            with self.subTest(flavour=flavour.__name__):
                env = Env(flavour)
                _run(env)
                self.assertEqual(_run(env, logo=b"", favicon=b""), "DESIGN_CHANGED")
                self.assertEqual(env.website_row()["logo"], DEFAULT_LOGO)
                self.assertEqual(
                    env.website_row()["favicon"], ICON_PREFIX + DEFAULT_FAVICON
                )

    def test_foreign_logo_stays(self) -> None:
        for flavour in (Odoo19, Odoo20):
            with self.subTest(flavour=flavour.__name__):
                env = Env(flavour)
                env.website_row()["logo"] = b"\x89PNG uploaded by an admin"
                _run(env)
                self.assertEqual(
                    env.website_row()["logo"], b"\x89PNG uploaded by an admin"
                )


if __name__ == "__main__":
    unittest.main()
