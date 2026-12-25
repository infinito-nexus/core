const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SHARED = path.join(PROJECT_ROOT, "roles/web-app-homeassistant/tests/e2e/playwright/_shared.js");
const BASE = "https://hub.example.org";
const AUTH_FLOW = "ha-authorize ha-auth-flow";
const SIGN_IN_FORM = `${AUTH_FLOW} form`;
const PROVIDER_CHOICE = "ha-authorize ha-pick-auth-provider ha-list-item";
const FIELDS = [`${SIGN_IN_FORM} input[name="username"]`, `${SIGN_IN_FORM} input[name="password"]`];
const LOCAL = "homeassistant";
const DIRECTORY = "command_line";
const WAIT_MS = 400;
const SETTLE_MS = 200;
const RENDER_MS = 10;
const BODY_MS = 50;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Args:
 *   defaultFlowMs: how long the POST /auth/login_flow of the default provider takes, null for never answering.
 *   directoryFlowMs: how long the POST /auth/login_flow of the picked provider takes.
 *
 * Returns:
 *   A fake page of the Home Assistant sign-in and its state. As ha-auth-flow of frontend 2026.7 does, the form
 *   element renders while its first flow is still loading, every provider change posts a flow of its own, and the
 *   answer that arrives last becomes the shown step whatever provider was picked in between. Playwright sees a
 *   response RENDER_MS before the page shows its step and hands its body out BODY_MS later, as the trace of CI
 *   run 46171362792 shows. `submittedTo` records the provider whose step held the form when the password was sent.
 */
function hubSignIn({ defaultFlowMs, directoryFlowMs }) {
  const state = { opened: false, picked: false, step: undefined, submittedTo: null, flows: 0 };
  const waiters = [];

  const startFlow = (handler, ms) => {
    if (ms === null) return;
    setTimeout(() => {
      state.flows += 1;
      const data = { flow_id: `${handler}-${state.flows}`, handler: [handler, null], type: "form" };
      const response = {
        request: () => ({ method: () => "POST" }),
        url: () => `${BASE}/auth/login_flow`,
        json: async () => {
          await sleep(BODY_MS);
          return data;
        },
      };
      const waiter = waiters.findIndex(({ predicate }) => predicate(response));
      if (waiter >= 0) waiters.splice(waiter, 1)[0].resolve(response);
      setTimeout(() => {
        state.step = data;
      }, RENDER_MS);
    }, ms);
  };

  const behaviours = {
    [SIGN_IN_FORM]: { isVisible: async () => state.opened },
    [AUTH_FLOW]: { evaluate: async (read) => read({ updateComplete: Promise.resolve(), step: state.step }) },
    [PROVIDER_CHOICE]: {
      count: async () => (state.picked ? 0 : 1),
      click: async () => {
        state.picked = true;
        startFlow(DIRECTORY, directoryFlowMs);
      },
    },
  };
  for (const field of FIELDS) {
    behaviours[field] = {
      isVisible: async () => state.step?.type === "form",
      fill: async () => {
        if (!state.step) throw new Error(`${field} is not rendered yet`);
      },
      press: async () => {
        state.submittedTo = state.step.handler[0];
      },
    };
  }

  const locate = (selector) => ({
    ...(behaviours[selector] || {}),
    locator: (inner) => locate(`${selector} ${inner}`),
  });

  const page = {
    locator: (selector) => locate(selector),
    waitForResponse: (predicate) => new Promise((resolve) => waiters.push({ predicate, resolve })),
    open: () => {
      state.opened = true;
      startFlow(LOCAL, defaultFlowMs);
    },
  };
  return { page, state };
}

/**
 * Args:
 *   subject: a fake locator.
 *   message: the failure message.
 *
 * Returns:
 *   The matchers _shared.js uses, each retried until it holds or its timeout passes, as Playwright's web-first
 *   assertions are.
 */
function pollingExpect(subject, message) {
  const until = async (holds, timeout) => {
    const deadline = Date.now() + timeout;
    while (!(await holds())) {
      if (Date.now() >= deadline) throw new Error(message || "the condition never held");
      await sleep(2);
    }
  };
  return {
    toBeVisible: (options) => until(() => subject.isVisible(), options.timeout),
    toHaveCount: (count) => until(async () => (await subject.count()) === count, WAIT_MS),
  };
}
pollingExpect.poll = (read, { timeout, message }) => ({
  toBe: async (expected) => {
    const deadline = Date.now() + timeout;
    let received = await read();
    while (received !== expected) {
      if (Date.now() >= deadline) throw new Error(`${message}: expected ${expected}, received ${received}`);
      await sleep(2);
      received = await read();
    }
  },
});

function loadSignInWithProvider() {
  return loadInternals(
    SHARED,
    ["signInWithProvider"],
    {
      "@playwright/test": { expect: pollingExpect },
      "./personas": {
        decodeDotenvQuotedValue: (value) => value,
        gotoOnion: async (page) => page.open(),
        normalizeBaseUrl: (value) => value,
      },
      "./timeouts": { resolveTimeout: () => WAIT_MS },
    },
    { URL },
  ).signInWithProvider;
}

test("the default flow still loading at the pick is not taken for the directory flow", async () => {
  const { page, state } = hubSignIn({ defaultFlowMs: 40, directoryFlowMs: 60 });

  await loadSignInWithProvider()(page, "LDAP", "administrator", "secret");
  await sleep(SETTLE_MS);

  assert.equal(state.submittedTo, DIRECTORY);
  assert.equal(state.step.handler[0], DIRECTORY);
});

test("the default flow answering after the directory flow cannot replace it under the typed credentials", async () => {
  const { page, state } = hubSignIn({ defaultFlowMs: 80, directoryFlowMs: 20 });

  await loadSignInWithProvider()(page, "LDAP", "biber", "secret");
  await sleep(SETTLE_MS);

  assert.equal(state.submittedTo, DIRECTORY);
  assert.equal(state.step.handler[0], DIRECTORY);
});

test("a sign-in whose default flow never loads fails before any provider is picked", async () => {
  const { page, state } = hubSignIn({ defaultFlowMs: null, directoryFlowMs: 20 });

  await assert.rejects(loadSignInWithProvider()(page, "LDAP", "biber", "secret"), /default provider/);

  assert.equal(state.picked, false);
  assert.equal(state.submittedTo, null);
});
