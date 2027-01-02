const { expect, test } = require("./onion-test");
const { resolveTimeout } = require("./timeouts");
const { gotoOnion } = require("./personas");

const recoveryKeys = new Map();
const reportersWithoutSteps = ["list", "github", "junit"];

const stepWait = () => ({ timeout: resolveTimeout(60_000) });

function assertNothingRecords() {
  const { config, project } = test.info();
  const { trace, screenshot, video } = project.use;
  const recorders = [
    ...Object.entries({ trace, screenshot, video }).filter(([, mode]) => mode !== "off"),
    ...config.reporter.filter(([name]) => !reportersWithoutSteps.includes(name)),
  ].map(([name]) => name);
  if (recorders.length > 0) {
    throw new Error(
      `A secret must not be recorded, but Playwright records with ${recorders.join(", ")}: set INFINITO_PLAYWRIGHT_NO_CAPTURE=true and pass no other reporter`
    );
  }
}

function withoutRecoveryKeys(text) {
  return [...recoveryKeys.values()].reduce((masked, key) => masked.replaceAll(key, "[recovery key]"), text);
}

async function hidingSecrets(page, step, action) {
  assertNothingRecords();
  await action().catch(async (error) => {
    await page.close();
    const [reason] = error.message.split("\n");
    const places = error.stack.split("\n").filter((line) => /^\s+at .*_verification\.js:\d+/.test(line));
    throw new Error(withoutRecoveryKeys([`${step}: ${reason}`, ...places].join("\n")));
  });
}

async function confirmWithRecoveryKey(page, username) {
  await page.getByRole("button", { name: /^use recovery key$/i }).click(stepWait());
  await hidingSecrets(page, "Confirm the device with the recovery key", async () => {
    await page.locator("#mx_securityKey").fill(recoveryKeys.get(username), stepWait());
    await page.locator(".mx_AccessSecretStorageDialog").getByRole("button", { name: /^continue$/i }).click(stepWait());
    await expect(page.getByRole("heading", { name: /^device verified$/i })).toBeVisible(stepWait());
  });
  await page.getByRole("button", { name: /^done$/i }).click(stepWait());
}

async function resetIdentity(page, password) {
  await page.getByRole("button", { name: /^can.t confirm\?$/i }).click(stepWait());
  await page.locator(".mx_Dialog").getByRole("button", { name: /^continue$/i }).click(stepWait());
  await hidingSecrets(page, "Reset the identity with the password", () =>
    page.locator('input[name="passwordField"]').fill(password, stepWait())
  );
  await page.locator(".mx_InteractiveAuthEntryComponents_passwordSection input[type=submit]").click(stepWait());
}

function confirmationHeading(page) {
  return page.getByRole("heading", { name: /confirm your digital identity/i }).first();
}

async function confirmDevice(page, username, password, personaLabel) {
  const skip = page.getByRole("button", { name: /skip\s+verification\s+for\s+now/i }).first();
  if (await skip.isVisible()) {
    throw new Error(`${personaLabel}: Element offers to skip the device verification although it is forced`);
  }
  const known = recoveryKeys.has(username);
  if (known) {
    await confirmWithRecoveryKey(page, username);
  } else {
    await resetIdentity(page, password);
  }
  await expect(confirmationHeading(page), `${personaLabel}: Element must accept the confirmed device`).toBeHidden(stepWait());
  return known ? "recovery-key" : "identity-reset";
}

async function ensureRecoveryKey(page, elementBaseUrl, username) {
  if (recoveryKeys.has(username)) return;
  const settings = page.locator(".mx_UserSettingsDialog");
  const button = (name) => settings.getByRole("button", { name }).first();
  await gotoOnion(page, `${elementBaseUrl}/#/settings`);
  await settings.getByRole("tab", { name: /^encryption$/i }).click(stepWait());
  await hidingSecrets(page, "Create the recovery key", async () => {
    await button(/^(get|create|change) recovery key$/i).click(stepWait());
    const shownKey = page.locator(".mx_KeyPanel_key");
    const proceed = button(/^continue$/i);
    await expect(proceed).toBeVisible(stepWait());
    if (!(await shownKey.isVisible())) await proceed.click(stepWait());
    recoveryKeys.set(username, (await shownKey.textContent(stepWait())).trim());
    await proceed.click(stepWait());
    await settings.locator('input[name="recoveryKey"]').fill(recoveryKeys.get(username), stepWait());
    await button(/^(finish set up|confirm new recovery key)$/i).click(stepWait());
    const done = button(/^done$/i);
    const changeKey = button(/^change recovery key$/i);
    await expect(done.or(changeKey).first()).toBeVisible(stepWait());
    if (await done.isVisible()) await done.click(stepWait());
    await expect(changeKey).toBeVisible(stepWait());
  });
  await button(/^close dialog$/i).click(stepWait());
  await expect(settings).toBeHidden(stepWait());
}

module.exports = { confirmationHeading, confirmDevice, ensureRecoveryKey };
