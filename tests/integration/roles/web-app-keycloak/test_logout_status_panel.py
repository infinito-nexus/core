from __future__ import annotations

import importlib
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.test_logout_status_panel"
)
DOMAINS = _unit.DOMAINS
ORIGIN = _unit.ORIGIN
_collapsed_panel = _unit._collapsed_panel

DRIVER = textwrap.dedent(
    """
    const assert = require("assert");
    const script = require("fs").readFileSync(process.argv[2], "utf8");
    const ORIGIN = process.argv[3];
    const domains = process.argv.slice(4);
    const LOGOUT_PATH = "/realms/x/protocol/openid-connect/logout";
    const GRACE = 20000;
    const SWEEP = 60000;

    function element(tag) {
      const node = {
        tag, children: [], style: { cssText: "" }, attrs: {},
        id: "", title: "", href: "",
        setAttribute(k, v) { this.attrs[k] = v; },
        appendChild(child) { this.children.push(child); return child; },
      };
      let text = "";
      Object.defineProperty(node, "textContent", {
        get() { return text; },
        set(value) { text = value; node.children.length = 0; },
        enumerable: true,
      });
      return node;
    }

    function harness(opts) {
      opts = opts || {};
      const body = element("body");
      const on = {};
      const onDoc = {};
      const timers = {};
      let next = 0;

      global.document = {
        readyState: opts.readyState || "complete",
        createElement: element,
        querySelector: () => null,
        getElementById: () => opts.existing || null,
        documentElement: { lang: opts.lang === undefined ? "en" : opts.lang },
        body,
        addEventListener(type, fn) { (onDoc[type] = onDoc[type] || []).push(fn); },
      };
      Object.defineProperty(globalThis, "navigator", {
        value: { language: opts.navigator || "en" },
        configurable: true,
        writable: true,
      });
      global.window = {
        location: {
          pathname: opts.path === undefined ? LOGOUT_PATH : opts.path,
          hostname: opts.hostname || "auth.example.test",
        },
        addEventListener(type, fn) {
          on[type] = on[type] || [];
          if (!on[type].includes(fn)) { on[type].push(fn); }
        },
        removeEventListener(type, fn) {
          on[type] = (on[type] || []).filter((f) => f !== fn);
        },
      };
      global.setTimeout = (fn, ms) => { next += 1; timers[next] = { fn, ms }; return next; };
      global.clearTimeout = (id) => { if (id && timers[id]) { timers[id].cleared = true; } };

      eval(script);

      const live = (ms) =>
        Object.keys(timers).map((k) => timers[k]).filter((t) => t.ms === ms && !t.cleared);
      const api = {
        body,
        domReady() { (onDoc.DOMContentLoaded || []).forEach((fn) => fn()); },
        send(data, origin = ORIGIN) { (on.message || []).forEach((fn) => fn({ origin, data })); },
        post(payload) { api.send(Object.assign({ source: "universal-logout" }, payload)); },
        armed: () => (on.beforeunload || []).length,
        guard: () => on.beforeunload[0],
        scheduled: (ms) => live(ms).length > 0,
        fire(ms) {
          const hit = live(ms).pop();
          assert.ok(hit, `no live timer at ${ms}ms`);
          hit.fn();
        },
        panel: () => body.children[0],
        status: () => body.children[0].children[0].textContent,
        hint: () => body.children[0].children[1].textContent,
        counter: () => body.children[0].children[2].textContent,
        list: () => body.children[0].children[3],
        rowState: (i) => body.children[0].children[3].children[i].children[1].children[0].textContent,
        rowName: (i) => body.children[0].children[3].children[i].children[0],
        rowLink: (i) => body.children[0].children[3].children[i].children[1].children[1],
      };
      return api;
    }

    (function paintsPessimisticallyFromHead() {
      const h = harness({ readyState: "loading" });
      assert.strictEqual(h.body.children.length, 0, "nothing rendered before DOM ready");
      h.domReady();
      assert.match(h.status(), /Checking your other sessions/, "silence must not read as success");
      assert.match(h.hint(), /do not close this page/i, "the hint must name the action");
      assert.strictEqual(h.armed(), 1, "guard armed before any message");
      assert.ok(h.scheduled(GRACE), "grace timer armed on load");
      assert.strictEqual(h.panel().attrs["role"], "status");
      assert.strictEqual(h.panel().attrs["aria-live"], "polite");
    })();

    (function staysOffEveryOtherKeycloakPage() {
      const h = harness({ path: "/realms/x/account" });
      assert.strictEqual(h.body.children.length, 0, "no panel outside the logout page");
      assert.strictEqual(h.armed(), 0, "no guard outside the logout page");
    })();

    (function conductorNeverLoads() {
      const h = harness({});
      h.fire(GRACE);
      assert.match(h.status(), /Could not check your other sessions/);
      assert.match(h.hint(), /sign out of the remaining services yourself/);
      assert.strictEqual(h.armed(), 0, "guard released when the check gave up");
      assert.strictEqual(h.list().children[0].children[0].href, ORIGIN, "offers the logout page");
    })();

    (function happyPath() {
      const h = harness({});
      h.post({ type: "start", domains });

      assert.match(h.status(), /Signing you out/);
      assert.match(h.hint(), /keep this page open/i, "tells the visitor to wait");
      assert.match(h.hint(), /usually takes a few seconds/, "sets an expectation");
      assert.strictEqual(h.counter(), "0 of 2 services signed out");
      assert.strictEqual(h.rowName(0).textContent, "Shop", "service name, not a URL");
      assert.strictEqual(h.rowName(0).title, domains[0], "full host kept on hover");
      assert.match(h.rowState(0), /signing out/, "state carries text, not just a glyph");
      assert.ok(h.scheduled(SWEEP), "sweep timer armed on start");

      let prevented = false;
      h.guard()({ preventDefault: () => { prevented = true; } });
      assert.ok(prevented, "guard holds the page while the sweep runs");

      h.post({ type: "host", host: domains[0], ok: true });
      assert.match(h.rowState(0), /signed out/);
      assert.strictEqual(h.counter(), "1 of 2 services signed out");

      h.post({ type: "host", host: domains[1], ok: false });
      assert.match(h.rowState(1), /failed/);
      assert.strictEqual(
        h.rowLink(1).href, domains[1] + "/logout?manual=1",
        "a failure must offer a way out",
      );

      h.send(
        { source: "universal-logout", type: "host", host: "https://evil.test", ok: true },
        "https://evil.test",
      );
      assert.strictEqual(h.list().children.length, 2, "foreign origin ignored");

      h.post({ type: "done", total: 2, failed: 1 });
      assert.match(h.status(), /except 1 of 2/);
      assert.match(h.hint(), /sign out of the rest yourself/);
      assert.strictEqual(h.armed(), 0, "guard released when done");
      assert.ok(!h.scheduled(SWEEP), "sweep timer cancelled when done");

      h.send({ source: "universal-logout", type: "start", domains }, "https://evil.test");
      assert.strictEqual(h.armed(), 0, "foreign origin cannot re-arm the guard");
    })();

    (function cleanSweepSaysYouMayLeave() {
      const h = harness({});
      h.post({ type: "start", domains });
      h.post({ type: "host", host: domains[0], ok: true });
      h.post({ type: "host", host: domains[1], ok: true });
      h.post({ type: "done", total: 2, failed: 0 });
      assert.match(h.status(), /Signed out on this device/);
      assert.match(h.hint(), /You can close this page now/, "answers the only question there is");
      assert.strictEqual(h.counter(), "2 of 2 services signed out");
      assert.strictEqual(h.armed(), 0);
    })();

    (function conductorDiesMidSweep() {
      const h = harness({});
      h.post({ type: "start", domains });
      h.post({ type: "host", host: domains[0], ok: true });
      assert.strictEqual(h.armed(), 1, "guard still armed while the sweep is incomplete");

      h.fire(SWEEP);
      assert.strictEqual(h.armed(), 0, "guard fails open when done never arrives");
      assert.match(h.status(), /Could not confirm every sign-out/, "a stall must state an outcome");
      assert.doesNotMatch(h.status(), /Signed out on this device/, "and must not claim success");
      assert.match(h.rowState(1), /not confirmed/, "the pending row says so");
      assert.strictEqual(h.rowLink(1).href, domains[1] + "/logout?manual=1");
      assert.match(h.rowState(0), /signed out/, "a confirmed row is left alone");
    })();

    (function onionSessionsGetTheirOwnExpectation() {
      const h = harness({ hostname: "abcdefghij.onion" });
      h.post({ type: "start", domains });
      assert.match(h.hint(), /Over Tor this can take a while/);
    })();

    (function followsTheLanguageKeycloakChose() {
      const h = harness({ lang: "de" });
      h.post({ type: "start", domains });
      assert.match(h.status(), /Sie werden von Ihren Diensten abgemeldet/);
      h.post({ type: "done", total: 2, failed: 0 });
      assert.match(h.hint(), /Sie können diese Seite jetzt schließen/);
      assert.strictEqual(h.panel().attrs["dir"], "ltr");
    })();

    (function aRegionalTagFallsBackToItsBaseLanguage() {
      const h = harness({ lang: "pt-BR" });
      h.post({ type: "start", domains });
      assert.match(h.status(), /A terminar a sua sessão/);
    })();

    (function theBrowserDecidesWhenKeycloakSaysNothing() {
      const h = harness({ lang: "", navigator: "ja-JP" });
      h.post({ type: "start", domains });
      assert.match(h.status(), /ログアウトしています/);
    })();

    (function anUnknownLanguageFallsBackToEnglish() {
      const h = harness({ lang: "klingon", navigator: "klingon" });
      h.post({ type: "start", domains });
      assert.match(h.status(), /Signing you out of your services/);
    })();

    (function rightToLeftLanguagesFlipThePanel() {
      const h = harness({ lang: "ar" });
      h.post({ type: "start", domains });
      assert.strictEqual(h.panel().attrs["dir"], "rtl", "Arabic must render right-to-left");
      assert.match(h.status(), /جارٍ تسجيل خروجك/);
    })();

    (function countersAreFilledNotConcatenated() {
      const h = harness({ lang: "de" });
      h.post({ type: "start", domains });
      h.post({ type: "host", host: domains[0], ok: true });
      assert.strictEqual(h.counter(), "1 von 2 Diensten abgemeldet");
      h.post({ type: "done", total: 2, failed: 1 });
      assert.match(h.status(), /Abgemeldet, außer bei 1 von 2 Diensten/);
      assert.doesNotMatch(h.status(), /\\{failed\\}|\\{total\\}/, "no placeholder may survive");
    })();

    console.log("OK");
    """
)


def _have_node() -> bool:
    return shutil.which("node") is not None


@unittest.skipUnless(_have_node(), "node is not available in PATH")
class TestLogoutStatusPanel(unittest.TestCase):
    def _collapsed(self) -> str:
        return _collapsed_panel()

    def test_the_panel_guides_the_visitor_through_every_outcome(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "panel.js"
            script.write_text(self._collapsed())
            driver = Path(tmp) / "driver.js"
            driver.write_text(DRIVER)

            proc = subprocess.run(
                ["node", str(driver), str(script), ORIGIN, *DOMAINS],
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
