const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { HOST, env, openTarget } = require("./_bar");
const { answeredCookies } = require("./personas/consent");

const VIEWPORTS = [
  { name: "desktop", width: 1280, height: 800 },
  { name: "phone", width: 390, height: 844 },
];
const CONTROLS = "a[href], button, input, select, textarea, [role='button'], [role='link'], [tabindex]:not([tabindex='-1'])";

async function coveredControls(page) {
  return page.evaluate(
    ({ hostSelector, controls }) => {
      const host = document.querySelector(hostSelector);
      const root = host && host.shadowRoot;
      if (!root) throw new Error("the bar is not on the page yet");
      const shown = [root.querySelector("nav"), root.querySelector(".tab")].find(
        (element) => element && !element.hidden,
      );
      if (!shown) throw new Error("the bar shows neither its strip nor its tab");
      const bar = shown.getBoundingClientRect();
      const found = [];
      for (const control of document.querySelectorAll(controls)) {
        if (!control.checkVisibility()) continue;
        const box = control.getBoundingClientRect();
        const left = Math.max(box.left, bar.left);
        const right = Math.min(box.right, bar.right, window.innerWidth);
        const top = Math.max(box.top, bar.top);
        const bottom = Math.min(box.bottom, bar.bottom, window.innerHeight);
        if (right <= left || bottom <= top) continue;
        const hit = document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
        if (hit === host) {
          found.push(`${control.tagName.toLowerCase()} "${(control.textContent || control.getAttribute("aria-label") || "").trim().slice(0, 40)}"`);
        }
      }
      return found;
    },
    { hostSelector: HOST, controls: CONTROLS },
  );
}

function register() {
  test("guest: the bar, in the state each role starts it in, covers no control of the start page", async ({ browser }) => {
    test.skip(env.targets.length === 0, "no deployed role has services.menu on");
    const findings = [];
    for (const viewport of VIEWPORTS) {
      const context = await browser.newContext({
        ignoreHTTPSErrors: true,
        viewport: { width: viewport.width, height: viewport.height },
      });
      // Exception: the page of web-svc-logout deletes every cookie, so each page starts with the answer written anew.
      await context.addInitScript((answers) => {
        for (const { name, value, domain, path } of answers) document.cookie = `${name}=${value}; domain=${domain}; path=${path}`;
      }, answeredCookies(process.env.LEGAL_CHECK_JSON));
      for (const target of env.targets) {
        // Exception: in a shared page the sign-in redirect of one start page aborts the load of the next (net::ERR_ABORTED).
        const page = await context.newPage();
        if (!(await openTarget(page, target))) continue;
        let covered;
        // Exception: a start page may send the browser on to the sign-in while the controls are read.
        await expect(async () => {
          await page.waitForLoadState("load");
          covered = await coveredControls(page);
        }).toPass({ timeout: resolveTimeout(30_000) });
        for (const control of covered) {
          findings.push(`${target.id} (${viewport.name}, ${target.folded ? "folded" : "open"}): ${control}`);
        }
      }
      await context.close();
    }
    expect(
      findings,
      `set services.menu.folded: true for these roles or move the control:\n${findings.join("\n")}`,
    ).toEqual([]);
  });
}

module.exports = { register };
