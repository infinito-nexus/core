"""The dashboard's frame script, rendered as deployed and run in Node."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-dashboard"
TEMPLATE = "templates/javascript/iframe.js.j2"

DRIVER = textwrap.dedent(
    """
    const script = require("fs").readFileSync(process.argv[2], "utf8");
    const imprint = { classes: new Set(["iframe-link"]), target: "" };
    imprint.classList = { remove: (name) => imprint.classes.delete(name) };
    global.window = { addEventListener() {} };
    global.document = {
      querySelectorAll: (selector) =>
        selector === "footer.footer a.iframe-link" && imprint.classes.has("iframe-link") ? [imprint] : [],
    };
    (0, eval)(script);
    console.log(JSON.stringify({ embedded: imprint.classes.has("iframe-link"), target: imprint.target }));
    """
)


def _lookup(name: str, *_args):
    return {"config": "", "debug": False}[name]


def _imprint_link(*, embeds: bool) -> dict:
    """Run the script on a page whose own footer embeds the imprint, as port-ui renders it.

    Args:
        embeds: the value of ``DASHBOARD_IMPRINT_IFRAME_ENABLED``.

    Returns:
        Whether the link still opens in the dashboard's iframe, and its target.
    """
    env = Environment(
        loader=FileSystemLoader(str(ROLE)),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "iframe.js"
        script.write_text(
            env.get_template(TEMPLATE).render(
                lookup=_lookup,
                DOMAIN_PRIMARY="example.test",
                DASHBOARD_IMPRINT_IFRAME_ENABLED=embeds,
            )
        )
        driver = Path(tmp) / "driver.js"
        driver.write_text(DRIVER)
        proc = subprocess.run(
            ["node", str(driver), str(script)],
            capture_output=True,
            text=True,
            check=True,
        )
    return json.loads(proc.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestFooterImprint(unittest.TestCase):
    def test_a_page_that_refuses_the_dashboard_opens_in_a_tab_of_its_own(self) -> None:
        self.assertEqual(
            _imprint_link(embeds=False), {"embedded": False, "target": "_blank"}
        )

    def test_a_bound_page_stays_embedded(self) -> None:
        self.assertEqual(_imprint_link(embeds=True), {"embedded": True, "target": ""})


if __name__ == "__main__":
    unittest.main()
