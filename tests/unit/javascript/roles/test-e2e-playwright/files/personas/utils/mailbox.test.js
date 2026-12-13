const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const Module = require("node:module");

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

function fakeMailboxPage(folders, { listLoadsLate = false, listNeverAttaches = false } = {}) {
  let current = "";
  let attached = false;
  let loaded = false;
  const rows = () => (loaded ? folders[current] || [] : []).filter((subject) => subject.includes(SUBJECT));
  return {
    on() {},
    goto: async (url) => {
      current = new URL(url).searchParams.get("_mbox");
      attached = !listLoadsLate;
      loaded = !listLoadsLate;
    },
    waitForTimeout: async () => {},
    waitForFunction: async () => {
      loaded = attached;
    },
    locator: () => ({
      first: () => ({
        waitFor: async () => {
          if (listNeverAttaches) throw new Error("locator.waitFor: Timeout exceeded");
          attached = true;
        },
      }),
      filter: () => ({
        count: async () => rows().length,
        first: () => ({ isVisible: async () => rows().length > 0 }),
      }),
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

test("a retry keeps the baseline of the first attempt", async () => {
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "mailbox-baseline-"));
  try {
    const folders = { INBOX: [SUBJECT] };
    const page = fakeMailboxPage(folders);
    const first = await mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(0, outputDir));
    folders.INBOX.push(SUBJECT);

    const retried = await mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(1, outputDir));

    assert.deepEqual(first, { INBOX: 1, "Junk Mail": 0 });
    assert.deepEqual(retried, first);
  } finally {
    fs.rmSync(outputDir, { recursive: true, force: true });
  }
});

test("the baseline counts only after the message list has attached and loaded", async () => {
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "mailbox-baseline-"));
  try {
    const page = fakeMailboxPage({ INBOX: [SUBJECT] }, { listLoadsLate: true });

    const baseline = await mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(0, outputDir));

    assert.deepEqual(baseline, { INBOX: 1, "Junk Mail": 0 });
  } finally {
    fs.rmSync(outputDir, { recursive: true, force: true });
  }
});

test("a message list that never attaches throws instead of a baseline of 0", async () => {
  const outputDir = fs.mkdtempSync(path.join(os.tmpdir(), "mailbox-baseline-"));
  try {
    const page = fakeMailboxPage({ INBOX: [SUBJECT] }, { listLoadsLate: true, listNeverAttaches: true });

    await assert.rejects(mailboxBaseline(page, BASE_URL, SUBJECT, fakeTestInfo(0, outputDir)), /Timeout/);
    assert.deepEqual(fs.readdirSync(outputDir), []);
  } finally {
    fs.rmSync(outputDir, { recursive: true, force: true });
  }
});
