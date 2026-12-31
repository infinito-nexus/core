const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const BASE = "https://element.example.test";

function expect(locator, message) {
  return {
    toBeVisible: async () => assert.ok(await locator.isVisible(), message),
    toBeEditable: async () => assert.ok(await locator.isVisible(), message),
  };
}
expect.poll = (read, { message }) => ({ toBe: async (wanted) => assert.equal(await read(), wanted, message) });

function signIn({ forced, afterLogin, heading }) {
  process.env.ELEMENT_BASE_URL = BASE;
  process.env.ELEMENT_FORCE_VERIFICATION = forced;
  const state = { screen: "login" };
  const calls = [];
  let clock = 0;
  const control = (visible, click) => {
    const locator = {
      first: () => locator,
      isVisible: async () => visible(),
      waitFor: async () => undefined,
      fill: async () => undefined,
      click: async () => click(),
    };
    return locator;
  };
  const page = {
    evaluate: async (read) => read(),
    waitForTimeout: async () => undefined,
    locator: (selector) =>
      control(
        () => state.screen === "login",
        () => {
          assert.match(selector, /mx_Login_submit/);
          state.screen = afterLogin;
        },
      ),
    getByRole: (_role, { name }) =>
      control(
        () => state.screen === "confirm" && name.test("Skip verification for now"),
        () => {
          calls.push("skip");
          state.screen = "home";
        },
      ),
  };
  const { signInViaElementPassword } = loadInternals(
    path.join(PROJECT_ROOT, "roles/web-app-matrix/tests/e2e/playwright/_shared.js"),
    ["signInViaElementPassword"],
    {
      "./onion-test": { expect },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./service-gating": { isServiceEnabled: () => false },
      "./personas": {
        decodeDotenvQuotedValue: (value) => value,
        gotoOnion: async () => undefined,
        normalizeBaseUrl: (value) => value,
        requireDotenvValue: (value) => value,
      },
      "./_verification": {
        confirmationHeading: () => control(() => state.screen === "confirm" && heading),
        confirmDevice: async (_page, username, password, personaLabel) => {
          calls.push(["confirm", username, password, personaLabel]);
          state.screen = "home";
          return "recovery-key";
        },
        ensureRecoveryKey: async (_page, elementBaseUrl, username) => {
          calls.push(["ensure key", elementBaseUrl, username]);
        },
      },
    },
    {
      Date: {
        now: () => {
          clock += 1_000;
          return clock;
        },
      },
      document: {
        querySelector: () => (state.screen === "home" ? {} : null),
        querySelectorAll: () => [],
      },
    },
  );
  return { run: () => signInViaElementPassword(page, "administrator", "secret", "first device"), calls };
}

test("a forced verification confirms the device, keeps a key and reports the way", async () => {
  const { run, calls } = signIn({ forced: "true", afterLogin: "confirm", heading: true });
  assert.equal(await run(), "recovery-key");
  assert.deepEqual(calls, [
    ["confirm", "administrator", "secret", "first device"],
    ["ensure key", BASE, "administrator"],
  ]);
});

test("a first device that Element lets in unasked still gets a recovery key", async () => {
  const { run, calls } = signIn({ forced: "true", afterLogin: "home", heading: false });
  assert.equal(await run(), null);
  assert.deepEqual(calls, [["ensure key", BASE, "administrator"]]);
});

test("a verification that is not forced is skipped and creates no key", async () => {
  const { run, calls } = signIn({ forced: "false", afterLogin: "confirm", heading: true });
  assert.equal(await run(), null);
  assert.deepEqual(calls, ["skip"]);
});

test("a forced verification never uses a skip button, also when its heading is unknown", async () => {
  const { run, calls } = signIn({ forced: "true", afterLogin: "confirm", heading: false });
  await assert.rejects(run(), /authenticated Element UI/);
  assert.deepEqual(calls, []);
});
