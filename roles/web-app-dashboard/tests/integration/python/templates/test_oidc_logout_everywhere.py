"""The dashboard's two logout choices, run against a fake Keycloak adapter.

The template is rendered the way the role deploys it, then driven in Node with
a stubbed page, ``fetch`` and adapter, so the order of the Account REST calls
and the outcome after every failure are checked without a browser.
"""

from __future__ import annotations

import importlib
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "roles.web-app-dashboard.tests.unit.python.templates.test_oidc_logout_everywhere"
)
DASHBOARD = _unit.DASHBOARD
KEYCLOAK = _unit.KEYCLOAK
REALM = _unit.REALM
TEMPLATE = _unit.TEMPLATE
_item = _unit._item
_render = _unit._render
_services = _unit._services

DRIVER = textwrap.dedent(
    """
    const assert = require("assert");
    const script = require("fs").readFileSync(process.argv[2], "utf8");
    const ACCOUNT = process.argv[3];
    const CLIENT_ID = process.argv[4];
    const DEVICE_ICON = process.argv[5];
    const EVERYWHERE_ICON = process.argv[6];
    const DASHBOARD = process.argv[7];

    function storage(seed) {
      const values = new Map(Object.entries(seed || {}));
      return {
        values,
        getItem: (k) => (values.has(k) ? values.get(k) : null),
        setItem: (k, v) => values.set(k, String(v)),
        removeItem: (k) => values.delete(k),
      };
    }

    async function mount({ authenticated = true, hash = "", search = "", stored = {}, answer = () => ({ ok: true, status: 204 }) } = {}) {
      const calls = [];
      const listeners = {};
      const prepended = [];
      const kc = {
        authenticated, token: "user-token", tokenParsed: null, logouts: [], logins: [],
        init: async () => authenticated,
        updateToken: async () => true,
        logout(options) { this.logouts.push(options); return Promise.resolve(); },
        login(options) { this.logins.push(options); return Promise.resolve(); },
      };
      globalThis.__fakeKeycloak = (config) => { kc.config = config; return kc; };
      global.sessionStorage = storage(stored);
      global.history = { replaceState: (_s, _t, url) => { global.window.location.hash = ""; calls.push(["replace", url]); } };
      global.window = {
        location: { hash, pathname: "/", search },
        addEventListener(type, fn, options) { (listeners[type] = listeners[type] || []).push({ fn, options }); },
      };
      global.document = {
        readyState: "complete",
        documentElement: { lang: "en" },
        querySelectorAll: () => [],
        querySelector: () => null,
        createElement: () => ({ setAttribute(k, v) { this[k] = v; } }),
        body: { prepend: (node) => prepended.push(node) },
        dispatchEvent: () => true,
        addEventListener() {},
      };
      global.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init.detail; } };
      Object.defineProperty(globalThis, "navigator", { value: { language: "en" }, configurable: true, writable: true });
      global.fetch = async (url, init) => {
        calls.push([init.method, url.replace(ACCOUNT, ""), init.headers.Authorization]);
        const reply = await answer(init.method, url.replace(ACCOUNT, ""));
        return { ok: reply.ok, status: reply.status, json: async () => reply.body };
      };
      (0, eval)(script);
      await settle();
      return { kc, calls, listeners, prepended, store: global.sessionStorage.values };
    }

    async function settle() {
      for (let i = 0; i < 20; i += 1) await new Promise((resolve) => setImmediate(resolve));
    }

    function click(page, iconClasses) {
      const classes = iconClasses.split(" ");
      const link = { querySelector: (selector) => (classes.includes(selector.replace(/^\\./, "")) ? {} : null) };
      const ev = { target: { closest: () => link }, prevented: false, stopped: false };
      ev.preventDefault = () => { ev.prevented = true; };
      ev.stopPropagation = () => { ev.stopped = true; };
      const capture = page.listeners.click.filter((l) => l.options && l.options.capture);
      assert.strictEqual(capture.length, 1, "one capture listener on window watches the Account menu");
      capture[0].fn(ev);
      return ev;
    }

    const APPLICATIONS = [
      { clientId: "mobile", offlineAccess: true },
      { clientId: "web", offlineAccess: false },
    ];

    (async () => {
      {
        const page = await mount({
          answer: (method, path) => (method === "GET" ? { ok: true, status: 200, body: APPLICATIONS } : { ok: true, status: 204 }),
        });
        const ev = click(page, EVERYWHERE_ICON);
        await settle();
        assert.ok(ev.prevented && ev.stopped, "the injected logout patch never sees the click");
        assert.deepStrictEqual(
          page.calls.map(([method, path]) => method + " " + path),
          ["GET /applications", "DELETE /applications/mobile/consent", "DELETE /sessions"],
          "offline tokens first, then every other session",
        );
        assert.ok(page.calls.every(([, , auth]) => auth === "Bearer user-token"), "only the user's own token is sent");
        assert.strictEqual(page.kc.logouts.length, 1, "then this device logs out");
        assert.strictEqual(page.kc.logouts[0].redirectUri, DASHBOARD + "?logout-result=everywhere", "the outcome rides on the post-logout redirect");
        assert.strictEqual(page.store.size, 0, "and not on session storage, which the logout sweep's Clear-Site-Data wipes");
        assert.strictEqual(page.kc.config.clientId, CLIENT_ID, "the token holder is the dashboard's own client");
      }
      {
        const page = await mount({
          answer: (method, path) =>
            method === "GET" ? { ok: true, status: 200, body: [] } : path === "/sessions" ? { ok: false, status: 500 } : { ok: true, status: 204 },
        });
        click(page, EVERYWHERE_ICON);
        await settle();
        assert.strictEqual(page.kc.logouts.length, 1, "a refused DELETE still logs this device out");
        assert.strictEqual(page.kc.logouts[0].redirectUri, DASHBOARD + "?logout-result=partial");
      }
      {
        const page = await mount({ answer: () => { throw new TypeError("Failed to fetch"); } });
        click(page, EVERYWHERE_ICON);
        await settle();
        assert.strictEqual(page.kc.logouts.length, 1, "a blocked request still logs this device out");
        assert.strictEqual(page.kc.logouts[0].redirectUri, DASHBOARD + "?logout-result=partial");
      }
      {
        const page = await mount();
        const ev = click(page, DEVICE_ICON);
        await settle();
        assert.ok(!ev.prevented, "Log out on this device navigates to the confirmation page");
        assert.ok(!ev.stopped, "and the injected logout patch may still align its URL");
        assert.strictEqual(page.kc.logouts.length, 0, "keycloak-js sends no id_token_hint");
        assert.strictEqual(page.kc.logins.length, 0);
        assert.deepStrictEqual(page.calls.filter((c) => c[0] !== "replace"), [], "this device sends no Account call");
        assert.strictEqual(page.prepended.length, 0);
      }
      {
        const page = await mount({ authenticated: true, hash: "#logout-everywhere" });
        await settle();
        assert.deepStrictEqual(page.calls[0], ["replace", "/"], "the marker leaves the address bar");
        assert.strictEqual(page.kc.logouts.length, 1, "the marker runs the everywhere choice");
      }
      {
        const page = await mount({ authenticated: false, hash: "#logout-everywhere" });
        assert.strictEqual(page.kc.logins.length, 1, "without a session the dashboard signs in first");
        assert.strictEqual(page.store.get("infinito-logout-pending"), "everywhere");
        assert.strictEqual(page.kc.logouts.length, 0);
      }
      {
        const page = await mount({ authenticated: true, stored: { "infinito-logout-pending": "everywhere" } });
        assert.strictEqual(page.kc.logouts.length, 1, "the choice runs after the sign-in returns");
        assert.ok(!page.store.has("infinito-logout-pending"));
      }
      {
        const page = await mount({ authenticated: false, search: "?logout-result=partial" });
        assert.strictEqual(page.prepended.length, 1, "the outcome is shown after the redirect");
        assert.strictEqual(page.prepended[0].role, "alert");
        assert.match(page.prepended[0].textContent, /Other devices may still be signed in/);
        assert.deepStrictEqual(page.calls[0], ["replace", "/"], "and leaves the address bar, so a reload shows it no more");
      }
      {
        const page = await mount({ authenticated: false, search: "?logout-result=everywhere" });
        assert.strictEqual(page.prepended[0].role, "status");
        assert.match(page.prepended[0].textContent, /Signed out everywhere/);
      }
      {
        const page = await mount({ authenticated: false, search: "?logout-result=forged" });
        assert.strictEqual(page.prepended.length, 0, "an unknown outcome shows nothing");
        assert.deepStrictEqual(page.calls[0], ["replace", "/"]);
      }
      console.log("OK");
    })().catch((error) => { console.error(error); process.exit(1); });
    """
)


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestDashboardLogoutChoices(unittest.TestCase):
    def test_both_choices_end_the_sessions_they_name_and_fail_safe(self) -> None:
        self.assert_choices(_render(TEMPLATE), DASHBOARD)

    def test_the_onion_dashboard_returns_through_the_issuer(self) -> None:
        self.assert_choices(
            _render(TEMPLATE, **_unit.ON_THE_ONION),
            _unit.LOGOUT_RETURN_DASHBOARD_URL + "tor",
        )

    def assert_choices(self, rendered: str, returns_to: str) -> None:
        """
        Args:
            rendered: the script of the dashboard.
            returns_to: the address the dashboard names as the end of a logout.
        """
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "oidc.js"
            script.write_text(rendered)
            driver = Path(tmp) / "driver.js"
            driver.write_text(DRIVER)
            proc = subprocess.run(
                [
                    "node",
                    str(driver),
                    str(script),
                    f"{KEYCLOAK}/realms/{REALM}/account",
                    _services("services.sso.oidc.clients.dashboard"),
                    _item("choice_device")["icon"]["class"],
                    _item("choice_everywhere")["icon"]["class"],
                    returns_to,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
