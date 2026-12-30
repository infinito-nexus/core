from __future__ import annotations

import importlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.test_logout_panel_loader"
)
ADMIN_PATH = _unit.ADMIN_PATH
LOGOUT_PATH = _unit.LOGOUT_PATH
_render_loader = _unit._render_loader


def _have_node() -> bool:
    return shutil.which("node") is not None


@unittest.skipUnless(_have_node(), "node is not available in PATH")
class TestLoaderBehaviour(unittest.TestCase):
    DOM = """
    const assert = require("assert");
    const script = require("fs").readFileSync(process.argv[2], "utf8");

    function element() {
      const node = {
        children: [], style: { cssText: "" }, attrs: {}, id: "", textContent: "",
        setAttribute(k, v) { this.attrs[k] = v; },
        appendChild(child) { this.children.push(child); return child; },
      };
      return node;
    }

    function run(pathname) {
      const appended = [];
      const body = element();
      const head = { appendChild: (node) => { appended.push(node); return node; } };
      let planted = null;
      global.document = {
        createElement: () => element(),
        getElementById: () => planted,
        querySelector: () => null,
        head,
        documentElement: head,
        body,
      };
      global.window = { location: { pathname } };
      eval(script);
      return { appended, body, plant: (v) => { planted = v; } };
    }
    """

    DRIVER = """
    assert.strictEqual(run("/realms/x/account").appended.length, 0, "no fetch off the logout path");
    assert.strictEqual(run("/realms/x/protocol/openid-connect/auth").appended.length, 0, "not on login");

    const r = run(process.argv[3]);
    assert.strictEqual(r.appended.length, 1, "exactly one panel request on the logout page");
    assert.match(r.appended[0].src, /^\\/infinito\\/logout-panel\\.[0-9a-f]+\\.js$/);
    assert.strictEqual(r.appended[0].defer, true, "the panel must not block rendering");

    assert.strictEqual(r.body.children.length, 0, "nothing is drawn while the panel may still load");
    r.appended[0].onerror();
    assert.strictEqual(r.body.children.length, 1, "a panel that cannot load must still say so");
    const stranded = r.body.children[0];
    assert.strictEqual(stranded.attrs["role"], "status");
    assert.match(stranded.children[0].textContent, /[A-Za-z]/, "the message carries text");
    assert.ok(stranded.children[1].textContent.length > 10, "and a way out");

    console.log("OK");
    """

    FIELD_LOCK_DRIVER = """
    const admin = run(process.argv[3]);
    assert.strictEqual(admin.appended.length, 1, "exactly one field lock request on the admin console");
    assert.match(admin.appended[0].src, /^\\/infinito\\/field-lock\\.[0-9a-f]+\\.js$/);
    assert.strictEqual(admin.appended[0].defer, true, "the field lock must not block rendering");
    for (const path of ["/realms/x/account", "/realms/x/protocol/openid-connect/auth", process.argv[4]]) {
      assert.ok(run(path).appended.every((tag) => !/field-lock/.test(tag.src)), "no field lock off the admin console");
    }

    console.log("OK");
    """

    def _node(self, driver_text: str, *paths: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "loader.js"
            stub.write_text(_render_loader())
            driver = Path(tmp) / "driver.js"
            driver.write_text(self.DOM + driver_text)

            proc = subprocess.run(
                ["node", str(driver), str(stub), *paths],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_the_loader_only_acts_on_the_logout_page(self) -> None:
        self._node(self.DRIVER, LOGOUT_PATH)

    def test_the_loader_fetches_the_field_lock_only_on_the_admin_console(
        self,
    ) -> None:
        self._node(self.FIELD_LOCK_DRIVER, ADMIN_PATH, LOGOUT_PATH)


if __name__ == "__main__":
    unittest.main()
