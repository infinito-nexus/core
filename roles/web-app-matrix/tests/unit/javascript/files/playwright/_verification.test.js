const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const BASE = "https://element.example.test";
const PASSWORD = "account-password";
const KEY = "EsTa bbbb cccc dddd eeee ffff gggg hhhh iiii jjjj kkkk llll";
const CAPTURE_OFF = { trace: "off", screenshot: "off", video: "off" };
const REPORTERS = [["list"], ["github"], ["junit", {}]];
const SILENT = { config: { reporter: REPORTERS }, project: { use: CAPTURE_OFF } };
const RECORDING = {
  trace: { ...SILENT, project: { use: { ...CAPTURE_OFF, trace: "retain-on-failure" } } },
  screenshot: { ...SILENT, project: { use: { ...CAPTURE_OFF, screenshot: "on" } } },
  video: { ...SILENT, project: { use: { ...CAPTURE_OFF, video: "on" } } },
  html: { ...SILENT, config: { reporter: [...REPORTERS, ["html", {}]] } },
};
const SETTINGS = ".mx_UserSettingsDialog";
const SECRET_FIELD = "#mx_securityKey";
const PASSWORD_FIELD = 'input[name="passwordField"]';

function expect(locator, message) {
  return {
    toBeVisible: async () => assert.ok(await locator.isVisible(), message),
    toBeHidden: async () => assert.ok(!(await locator.isVisible()), message),
  };
}

function loadHelper(run) {
  return loadInternals(
    path.join(PROJECT_ROOT, "roles/web-app-matrix/tests/e2e/playwright/_verification.js"),
    ["confirmDevice", "ensureRecoveryKey"],
    {
      "./onion-test": { expect, test: { info: () => run.info } },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./personas": { gotoOnion: async (page, url) => page.open(url) },
    },
    {},
  );
}

function typeInto(state) {
  return (value) => {
    state.typed = value;
  };
}

function opener(state) {
  return (next) => () => {
    state.screen = next;
  };
}

function confirmationControls(state, skippable) {
  const go = opener(state);
  const type = typeInto(state);
  return [
    { role: "heading", name: "Confirm your digital identity", on: ["confirm"] },
    { role: "button", name: "Skip verification for now", on: skippable ? ["confirm"] : [], click: go("home") },
    { role: "button", name: "Can’t confirm?", on: ["confirm"], click: go("reset") },
    { role: "button", name: "Use recovery key", on: ["confirm"], click: go("ask-key") },
    { scope: ".mx_Dialog", role: "button", name: "Continue", on: ["reset"], click: go("ask-password") },
    { selector: PASSWORD_FIELD, on: ["ask-password"], fill: type },
    {
      selector: ".mx_InteractiveAuthEntryComponents_passwordSection input[type=submit]",
      on: ["ask-password"],
      click: () => {
        assert.equal(state.typed, PASSWORD);
        state.resets += 1;
        state.serverKey = null;
        state.screen = "home";
      },
    },
    { selector: SECRET_FIELD, on: ["ask-key"], fill: type },
    {
      scope: ".mx_AccessSecretStorageDialog",
      role: "button",
      name: "Continue",
      on: ["ask-key"],
      click: () => {
        assert.equal(state.typed, state.serverKey);
        state.keyUses += 1;
        state.screen = "verified";
      },
    },
    { role: "heading", name: "Device verified", on: ["verified"] },
    { role: "button", name: "Done", on: ["verified"], click: go("home") },
  ];
}

function settingsControls(state, intro, finish) {
  const go = opener(state);
  return [
    { scope: SETTINGS, role: "tab", name: "Encryption", on: ["settings"], click: go("encryption") },
    {
      scope: SETTINGS,
      role: "button",
      name: "Get recovery key",
      on: ["encryption"],
      click: go(intro ? "key-intro" : "key-shown"),
    },
    { scope: SETTINGS, role: "button", name: "Continue", on: ["key-intro"], click: go("key-shown") },
    { selector: ".mx_KeyPanel_key", on: ["key-shown"], text: KEY },
    { scope: SETTINGS, role: "button", name: "Continue", on: ["key-shown"], click: go("key-form") },
    { scope: SETTINGS, selector: 'input[name="recoveryKey"]', on: ["key-form"], fill: typeInto(state) },
    {
      scope: SETTINGS,
      role: "button",
      name: "Finish set up",
      on: ["key-form"],
      click: () => {
        state.serverKey = state.typed;
        state.screen = finish ? "key-saved" : "key-active";
      },
    },
    { scope: SETTINGS, role: "button", name: "Done", on: ["key-saved"], click: go("key-active") },
    { scope: SETTINGS, role: "button", name: "Change recovery key", on: ["key-active"] },
    { scope: SETTINGS, role: "button", name: "Close dialog", on: ["key-active"], click: go("home") },
  ];
}

function locatorsOver(controls, state, failure) {
  return function locate(matches) {
    const shown = () => controls.find((control) => control.on.includes(state.screen) && matches(control));
    const act = async (action, argument) => {
      const control = shown();
      if (!control) throw new Error(`locator.${action}: Timeout 60000ms exceeded.`);
      if (action === "fill" && control.selector in failure) throw new Error(failure[control.selector]);
      return control[action](argument);
    };
    return {
      matches,
      isVisible: async () => shown() !== undefined,
      click: async () => act("click"),
      fill: async (value) => act("fill", value),
      textContent: async () => shown().text,
      first: () => locate(matches),
      or: (other) => locate((control) => matches(control) || other.matches(control)),
      getByRole: (role, { name }) => locate((control) => matches(control) && control.role === role && name.test(control.name)),
      locator: (selector) => locate((control) => matches(control) && control.selector === selector),
    };
  };
}

function element({ screen, intro, finish, skippable, failure }) {
  const state = { screen, serverKey: null, typed: null, resets: 0, keyUses: 0, closed: false };
  const controls = [...confirmationControls(state, skippable), ...settingsControls(state, intro, finish)];
  const locate = locatorsOver(controls, state, failure);
  const page = {
    open(url) {
      assert.equal(url, `${BASE}/#/settings`);
      state.screen = "settings";
    },
    close: async () => {
      state.closed = true;
    },
    getByRole: (role, options) => locate(() => true).getByRole(role, options),
    locator: (selector) => locate((control) => control.selector === selector || control.scope === selector),
  };
  return { page, state };
}

const BROWSER = { screen: "confirm", intro: false, finish: true, skippable: false, failure: {} };

async function failureOf(promise) {
  return promise.then(
    () => assert.fail("the call must fail"),
    (error) => error,
  );
}

test("a skip button on a forced verification fails the sign-in and is not used", async () => {
  const { confirmDevice } = loadHelper({ info: SILENT });
  const { page, state } = element({ ...BROWSER, skippable: true });
  const error = await failureOf(confirmDevice(page, "administrator", PASSWORD, "administrator"));
  assert.match(error.message, /administrator: Element offers to skip the device verification although it is forced/);
  assert.equal(state.screen, "confirm");
});

test("a device without a known recovery key is confirmed by a reset of the identity", async () => {
  const { confirmDevice } = loadHelper({ info: SILENT });
  const { page, state } = element(BROWSER);
  assert.equal(await confirmDevice(page, "administrator", PASSWORD, "administrator"), "identity-reset");
  assert.equal(state.screen, "home");
  assert.equal(state.resets, 1);
});

for (const [version, screens] of Object.entries({
  "1.12.28": { intro: true, finish: false },
  "1.12.38": { intro: false, finish: true },
})) {
  test(`Element ${version}: a created recovery key confirms the next device of that user only`, async () => {
    const { confirmDevice, ensureRecoveryKey } = loadHelper({ info: SILENT });
    const { page, state } = element({ ...BROWSER, ...screens, screen: "home" });
    await ensureRecoveryKey(page, BASE, "administrator");
    assert.equal(state.serverKey, KEY);
    assert.equal(state.screen, "home");

    state.screen = "confirm";
    assert.equal(await confirmDevice(page, "administrator", PASSWORD, "administrator"), "recovery-key");
    assert.equal(state.screen, "home");
    assert.equal(state.keyUses, 1);
    assert.equal(state.resets, 0);

    state.screen = "confirm";
    assert.equal(await confirmDevice(page, "biber", PASSWORD, "biber"), "identity-reset");
  });
}

test("a user with a known recovery key gets no second one", async () => {
  const { ensureRecoveryKey } = loadHelper({ info: SILENT });
  const { page, state } = element({ ...BROWSER, screen: "home" });
  await ensureRecoveryKey(page, BASE, "administrator");
  state.serverKey = "first key";
  await ensureRecoveryKey(page, BASE, "administrator");
  assert.equal(state.serverKey, "first key");
});

for (const [recorder, recording] of Object.entries(RECORDING)) {
  test(`a recovery key is neither shown nor typed while Playwright records with ${recorder}`, async () => {
    const run = { info: recording };
    const { confirmDevice, ensureRecoveryKey } = loadHelper(run);
    const { page, state } = element({ ...BROWSER, screen: "home" });
    const refusal = new RegExp(`Playwright records with ${recorder}: set INFINITO_PLAYWRIGHT_NO_CAPTURE=true`);
    const creation = await failureOf(ensureRecoveryKey(page, BASE, "administrator"));
    assert.match(creation.message, refusal);
    assert.equal(state.serverKey, null);
    assert.equal(state.screen, "encryption");

    run.info = SILENT;
    await ensureRecoveryKey(page, BASE, "administrator");
    run.info = recording;
    state.screen = "confirm";
    state.typed = null;
    const confirmation = await failureOf(confirmDevice(page, "administrator", PASSWORD, "administrator"));
    assert.match(confirmation.message, refusal);
    assert.equal(state.typed, null);
  });
}

for (const [place, message] of Object.entries({
  "the call log": `locator.fill: Timeout 60000ms exceeded.\nCall log:\n  - fill("${KEY}")`,
  "the first line": `locator.fill: "${KEY}" was not accepted`,
})) {
  test(`a failed step names itself and hides a recovery key in ${place}`, async () => {
    const failure = {};
    const { confirmDevice, ensureRecoveryKey } = loadHelper({ info: SILENT });
    const { page, state } = element({ ...BROWSER, screen: "home", failure });
    failure['input[name="recoveryKey"]'] = message;
    const creation = await failureOf(ensureRecoveryKey(page, BASE, "administrator"));
    assert.match(creation.message, /^Create the recovery key: locator\.fill: /);

    state.closed = false;
    state.screen = "confirm";
    failure[SECRET_FIELD] = message;
    const confirmation = await failureOf(confirmDevice(page, "administrator", PASSWORD, "administrator"));
    assert.match(confirmation.message, /^Confirm the device with the recovery key: locator\.fill: /);

    for (const error of [creation, confirmation]) {
      assert.equal(`${error.message}${error.stack}`.includes(KEY), false);
      assert.match(error.message, /\n\s+at .*_verification\.js:\d+/);
      assert.equal(error.message.includes("Call log"), false);
      assert.equal(error.cause, undefined);
    }
    assert.equal(state.closed, true);
  });
}

test("a failed reset hides the password", async () => {
  const failure = { [PASSWORD_FIELD]: `locator.fill: Timeout 60000ms exceeded.\nCall log:\n  - fill("${PASSWORD}")` };
  const { confirmDevice } = loadHelper({ info: SILENT });
  const { page, state } = element({ ...BROWSER, failure });
  const error = await failureOf(confirmDevice(page, "administrator", PASSWORD, "administrator"));
  assert.match(error.message, /^Reset the identity with the password: locator\.fill: Timeout 60000ms exceeded\.\n\s+at /);
  assert.equal(`${error.message}${error.stack}`.includes(PASSWORD), false);
  assert.equal(state.closed, true);
});
