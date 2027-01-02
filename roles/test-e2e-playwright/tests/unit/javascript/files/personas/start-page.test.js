const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

process.env.PLAYWRIGHT_NETWORK_SUFFIXES = JSON.stringify({ tor: ".onion" });

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const FILES = path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files");
const { START_PAGE_TIMEOUT_MS, captureStartPage } = require(path.join(FILES, "personas/start-page.js"));
const { resolveTimeout } = require(path.join(FILES, "timeouts.js"));

const PICTURE = "start-page.png";

const works = async () => {};

function fakePage({ load, screenshot }) {
  const taken = [];
  const waits = [];
  return {
    taken,
    waits,
    waitForLoadState: (state, options) => {
      waits.push(options.timeout);
      return load();
    },
    screenshot: async (options) => {
      waits.push(options.timeout);
      await screenshot();
      taken.push(options.path);
    },
  };
}

test("one screenshot is taken at the given path", async () => {
  const page = fakePage({ load: works, screenshot: works });
  assert.equal(await captureStartPage(page, PICTURE), true);
  assert.deepEqual(page.taken, [PICTURE]);
});

test("a page that never finishes loading still gives its picture", async () => {
  const page = fakePage({ load: () => Promise.reject(new Error("Timeout 5000ms exceeded")), screenshot: works });
  assert.equal(await captureStartPage(page, PICTURE), true);
  assert.deepEqual(page.taken, [PICTURE]);
});

test("all waits together fit into the time the calling test grants, also over Tor", async () => {
  for (const address of ["https://app.example.test", `http://${"a".repeat(56)}.onion`]) {
    process.env.APP_BASE_URL = address;
    const page = fakePage({ load: works, screenshot: works });
    await captureStartPage(page, PICTURE);
    assert.equal(page.waits.length, 2);
    assert.ok(page.waits[0] + page.waits[1] <= resolveTimeout(START_PAGE_TIMEOUT_MS), `waits of ${page.waits} ms`);
  }
});

test("a failed screenshot warns instead of throwing", async (t) => {
  const warnings = [];
  t.mock.method(console, "warn", (line) => warnings.push(line));
  const page = fakePage({ load: works, screenshot: () => Promise.reject(new Error("Target closed\nstack")) });
  assert.equal(await captureStartPage(page, PICTURE), false);
  assert.deepEqual(warnings, ["no start page picture: Target closed"]);
});
