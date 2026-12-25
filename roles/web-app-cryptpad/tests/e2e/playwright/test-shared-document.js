const { randomBytes } = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceDisabled, skipUnlessServiceEnabled } = require("./service-gating");
const { gotoOnion } = require("./personas");
const {
  application,
  createDocument,
  destroyDocument,
  env,
  expectText,
  isPasswordPage,
  openBiberAccount,
  openLocalAdministrator,
  signOut,
  visit,
  withBiberAsUser,
  writeText,
} = require("./_shared");

const OWN_HOSTS = [env.baseUrl, env.sandboxUrl, env.oidcIssuerUrl].filter(Boolean).map((url) => new URL(url).host);

/**
 * Args:
 *   request: a request of a recorded page.
 *
 * Returns:
 *   Whether the sign-in page asks for a part of itself, such as its style, on another host of the platform.
 */
function isPartOfSignInPage(request) {
  if (!env.oidcIssuerUrl || request.isNavigationRequest()) {
    return false;
  }
  const { origin, hostname } = new URL(env.oidcIssuerUrl);
  const platform = hostname.slice(hostname.indexOf("."));
  return request.frame().url().startsWith(`${origin}/`) && new URL(request.url()).hostname.endsWith(platform);
}

function formulaBar(app) {
  const editor = app.frameLocator("iframe[name='frameEditor']");
  return { name: editor.locator("#ce-cell-name"), content: editor.locator("#ce-cell-content") };
}

async function writeCell(app, page, words) {
  const { name, content } = formulaBar(app);
  await expect(name, "the spreadsheet shows its first cell").toHaveValue(/^[A-Z]+\d+$/, {
    timeout: resolveTimeout(120_000),
  });
  await content.click({ timeout: resolveTimeout(30_000) });
  await page.keyboard.type(words);
  const cell = await name.inputValue();
  await page.keyboard.press("Enter");
  await expect(content, "the spreadsheet takes the words and goes to the next cell").toHaveValue("");
  return cell;
}

async function expectCell(app, words, cell) {
  const { name, content } = formulaBar(app);
  await expect(async () => {
    await name.fill(cell);
    await name.press("Enter");
    await expect(content, `the second browser shows the words in ${cell}`).toHaveValue(words, {
      timeout: resolveTimeout(2_000),
    });
  }).toPass({ timeout: resolveTimeout(120_000) });
}

const DOCUMENTS = {
  text: { type: "code", write: writeText, expectWords: expectText },
  spreadsheet: { type: "sheet", write: writeCell, expectWords: expectCell },
};

async function recordTraffic(page) {
  await page.addInitScript((origin) => {
    if (window.location.origin === origin) {
      window.localStorage.setItem("CryptPad_noWorkers", "1");
    }
  }, new URL(env.baseUrl).origin);

  const traffic = { sent: [], hosts: new Set() };
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (!/^(http|ws)s?:$/.test(url.protocol)) {
      return;
    }
    const body = request.postDataBuffer();
    traffic.sent.push(url.origin + url.pathname + url.search, body === null ? "" : body.toString("latin1"));
    if (!isPartOfSignInPage(request)) {
      traffic.hosts.add(url.host);
    }
  });
  page.on("websocket", (socket) => {
    traffic.hosts.add(new URL(socket.url()).host);
    socket.on("framesent", ({ payload }) => traffic.sent.push(payload.toString("latin1")));
  });
  return traffic;
}

async function copyShareLink(page, type) {
  await application(page).getByRole("button", { name: "Share", exact: true }).click({ timeout: resolveTimeout(30_000) });
  const link = page.frameLocator("#sbox-secure-iframe").locator("#cp-share-link-preview").first();
  await expect(link, "the share menu shows the link to edit").toHaveValue(new RegExp(`#/2/${type}/edit/`), {
    timeout: resolveTimeout(30_000),
  });
  const address = await link.inputValue();
  await page.keyboard.press("Escape");
  return address;
}

function documentOf(page, type, link) {
  return page.evaluate(
    ([kind, hash]) =>
      new Promise((resolve) => {
        window.require(["/common/common-hash.js"], (Hash) => resolve(Hash.getSecrets(kind, hash).channel));
      }),
    [type, new URL(link).hash.slice(1)]
  );
}

async function writeAndRead({ browser, writer, written, kind }) {
  const { type, write, expectWords } = DOCUMENTS[kind];
  const words = `The beaver counts ${randomBytes(12).toString("hex")} branches.`;
  const place = await write(application(writer), writer, words);
  const link = await copyShareLink(writer, type);
  const key = new URL(link).hash.split("/edit/")[1].split("/")[0];

  const second = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const reader = await second.newPage();
    const read = await recordTraffic(reader);
    await visit(reader, link, env.administrator);
    await expectWords(application(reader), words, place);

    const document = await documentOf(writer, type, link);
    for (const [person, { sent }] of Object.entries({ writer: written, reader: read })) {
      expect(sent.join("\n").includes(document), `the recorded traffic of the ${person} holds the document's id`).toBe(true);
    }
    const sent = [...written.sent, ...read.sent].join("\n");
    expect(sent.includes(words), "no server gets the words").toBe(false);
    expect(sent.includes(key), "no server gets the key of the document").toBe(false);
    expect(
      [...written.hosts, ...read.hosts].filter((host) => !OWN_HOSTS.includes(host)),
      "no request leaves the platform"
    ).toEqual([]);

    const app = application(reader);
    await app.locator(".cp-toolbar-user-dropdown").click({ timeout: resolveTimeout(30_000) });
    await app.locator(".cp-toolbar-menu-login").click({ timeout: resolveTimeout(30_000) });
    await reader.waitForURL((url) => url.pathname === "/login/" || isPasswordPage(url), {
      timeout: resolveTimeout(60_000),
    });
  } finally {
    await second.close();
  }
}

async function shareDocument({ browser, writer, openAccount, kind }) {
  const written = await recordTraffic(writer);
  await openAccount(writer);
  await createDocument(writer, DOCUMENTS[kind].type);
  try {
    await writeAndRead({ browser, writer, written, kind });
  } finally {
    await destroyDocument(writer);
  }

  await gotoOnion(writer, `${env.baseUrl}/drive/`);
  await signOut(writer);
}

for (const kind of Object.keys(DOCUMENTS)) {
  test(`biber: a second person reads a shared ${kind} through its link, the server cannot`, async ({ browser, page }) => {
    skipUnlessServiceEnabled("sso");
    test.setTimeout(resolveTimeout(420_000)); // two sign-ins, a new account and two starts of the editor

    await withBiberAsUser(browser, () => shareDocument({ browser, writer: page, openAccount: openBiberAccount, kind }));
  });

  test(`administrator: a guest reads a shared ${kind} through its link, the server cannot`, async ({ browser, page }) => {
    skipUnlessServiceDisabled("sso");
    test.setTimeout(resolveTimeout(360_000)); // the local sign-in and two starts of the editor

    await shareDocument({ browser, writer: page, openAccount: openLocalAdministrator, kind });
  });
}
