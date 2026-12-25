const { test, expect } = require("@playwright/test");
const { HOST, env, openTarget } = require("./_bar");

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
      if (!root) return [];
      const shown = [root.querySelector("nav"), root.querySelector(".tab")].find(
        (element) => element && !element.hidden,
      );
      if (!shown) return [];
      const bar = shown.getBoundingClientRect();
      const found = [];
      for (const control of document.querySelectorAll(controls)) {
        const box = control.getBoundingClientRect();
        if (box.width === 0 || box.height === 0) continue;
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
      const page = await context.newPage();
      for (const target of env.targets) {
        await openTarget(page, target);
        await page.waitForLoadState("load");
        for (const control of await coveredControls(page)) {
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
