const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const Module = require("node:module");

process.env.PLAYWRIGHT_NETWORK_SUFFIXES = JSON.stringify({ tor: ".onion" });

const loadModule = Module._load;
Module._load = function (request, ...rest) {
  return request === "@playwright/test" ? { expect: () => ({}) } : loadModule.call(this, request, ...rest);
};

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../../..");
const { mailboxBaseline, waitForEmailInMailbox } = require(
  path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/mailbox.js"),
);

Module._load = loadModule;

const BASE_URL = "https://webmail.example.org";
const SUBJECT = "Password Reset Confirmation";

function fakeMailboxPage(folders, { listLoadsLate = false, listNeverAttaches = false, unreachable = [] } = {}) {
  let current = "";
  let attached = false;
  let loaded = false;
  const rows = () => (loaded ? folders[current] || [] : []).filter((subject) => subject.includes(SUBJECT));
  const filtered = () => ({
    count: async () => rows().length,
    first: () => ({ isVisible: async () => rows().length > 0 }),
  });
  const inFakeWindow = (fn, arg) => {
    const previous = globalThis.window;
    globalThis.window = { rcmail: { loaded, env: { mailbox: current } }, jQuery: { active: 0 } };
    try {
      return fn(arg);
    } finally {
      globalThis.window = previous;
    }
  };
  return {
    on() {},
    goto: async (url) => {
      const mailbox = new URL(url).searchParams.get("_mbox");
      if (unreachable.includes(mailbox)) throw new Error(`page.goto: net::ERR_TIMED_OUT for ${mailbox}`);
      current = mailbox;
      attached = !listLoadsLate;
      loaded = !listLoadsLate;
    },
    waitForTimeout: async () => {},
    evaluate: async (fn, arg) => inFakeWindow(fn, arg),
    waitForFunction: async (predicate, arg) => {
      loaded = attached;
      if (!inFakeWindow(predicate, arg)) throw new Error("page.waitForFunction: Timeout exceeded");
    },
    locator: () => ({
      first: () => ({
        waitFor: async () => {
          if (listNeverAttaches) throw new Error("locator.waitFor: Timeout exceeded");
          attached = true;
        },
      }),
      locator: () => ({ filter: filtered }),
      filter: filtered,
    }),
  };
}

function fakeTestInfo(retry, outputDir) {
  return { retry, testId: "email-reset", project: { outputDir } };
}

test("a message an earlier run left in the mailbox does not count", async () => {
  const page = fakeMailboxPage({ INBOX: [SUBJECT] });

  await assert.rejects(
    waitForEmailInMailbox(page, BASE_URL, SUBJECT, 50, { INBOX: 1, "Junk Mail": 0 }),
    /Timed out waiting for a message matching/,
  );
});

test("a message that arrives after the baseline is returned", async () => {
  const folders = { INBOX: [SUBJECT] };
  const page = fakeMailboxPage(folders);
  folders["Junk Mail"] = [SUBJECT];

  const row = await waitForEmailInMailbox(page, BASE_URL, SUBJECT, 1_000, { INBOX: 1, "Junk Mail": 0 });

  assert.equal(await row.isVisible(), true);
});

test("a caller without a baseline still gets any matching message", async () => {
  const page = fakeMailboxPage({ INBOX: [SUBJECT] });

  const row = await waitForEmailInMailbox(page, BASE_URL, SUBJECT, 1_000);

  assert.equal(await row.isVisible(), true);
});

async function withOutputDir(run) {
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "mailbox-baseline-"));
  try {
    await run(outputDir);
  } finally {
    fs.rmSync(outputDir, { recursive: true, force: true });
  }
}

async function assertBaselineRejectsWithoutStoring(pageOptions, failingWait) {
  await withOutputDir(async (outputDir) => {
    const page = fakeMailboxPage({ INBOX: [SUBJECT] }, pageOptions);

    await assert.rejects(mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(0, outputDir)), failingWait);
    assert.deepEqual(fs.readdirSync(outputDir), []);
  });
}

test("a retry keeps the baseline of the first attempt", () =>
  withOutputDir(async (outputDir) => {
    const folders = { INBOX: [SUBJECT] };
    const page = fakeMailboxPage(folders);
    const first = await mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(0, outputDir));
    folders.INBOX.push(SUBJECT);

    const retried = await mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(1, outputDir));

    assert.deepEqual(first, { INBOX: 1, "Junk Mail": 0 });
    assert.deepEqual(retried, first);
  }));

test("the baseline counts only after the message list has attached and loaded", () =>
  withOutputDir(async (outputDir) => {
    const page = fakeMailboxPage({ INBOX: [SUBJECT] }, { listLoadsLate: true });

    const baseline = await mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(0, outputDir));

    assert.deepEqual(baseline, { INBOX: 1, "Junk Mail": 0 });
  }));

test("a message list that never attaches throws instead of a baseline of 0", () =>
  assertBaselineRejectsWithoutStoring({ listNeverAttaches: true }, /locator\.waitFor/));

test("a folder that fails to open throws instead of counting the previous folder", () =>
  assertBaselineRejectsWithoutStoring({ unreachable: ["Junk Mail"] }, /waitForFunction/));

test("a poll whose folder switch fails does not read the previous folder", async () => {
  const page = fakeMailboxPage({ INBOX: [SUBJECT] }, { unreachable: ["Junk Mail"] });

  await assert.rejects(
    waitForEmailInMailbox(page, BASE_URL, SUBJECT, 50, { INBOX: 1, "Junk Mail": 0 }),
    /Timed out waiting for a message matching/,
  );
});
