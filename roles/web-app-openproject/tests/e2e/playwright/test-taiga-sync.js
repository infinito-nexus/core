const { test, expect } = require("@playwright/test");

const {
  assertUnauthenticatedLanding,
  decodeDotenvJsonList,
  gotoOnion,
  inAppLogout,
  performKeycloakLoginForm,
  requireDotenvValue,
} = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { adminUsername } = require("./_shared");
const { SYNC_WAIT, arrives, cleanUp, removeAll, send, withProject } = require("./_sync");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

/**
 * @param {import('@playwright/test').BrowserContext} context
 * @param {string} address of Taiga
 */
async function openTaiga(context, address) {
  const page = await context.newPage();
  await gotoOnion(page, `${address}/login`);
  const name = requireDotenvValue(process.env.OIDC_BUTTON_TEXT, "OIDC_BUTTON_TEXT");
  await page.getByRole("link", { name }).or(page.getByRole("button", { name })).first().click({ timeout: resolveTimeout(60_000) });
  await performKeycloakLoginForm(page, adminUsername, requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"));
  await expect
    .poll(() => page.evaluate(() => window.localStorage.getItem("token")), { timeout: resolveTimeout(60_000), message: "Taiga keeps a token after the sign-in" })
    .toBeTruthy();
  return page;
}

/**
 * Sign in to both applications, open the project they share, and leave neither a story nor a session behind.
 *
 * @param {object} fixtures `browser` and `page` of the test
 * @param {(sides: {openproject: object, taiga: object, stamp: string}) => Promise<void>} work gives every story a title that ends with the stamp
 */
async function withBoth({ browser, page }, work) {
  skipUnlessServiceEnabled("nodered");
  skipUnlessServiceEnabled("taiga");
  test.skip(process.env.TAIGA_SYNC_ENABLED !== "true", "TAIGA_SYNC_ENABLED is not true");
  test.setTimeout(resolveTimeout(5 * SYNC_WAIT)); // slowest step: waiting until a run of the sync carries a change over
  const address = requireDotenvValue(process.env.TAIGA_BASE_URL, "TAIGA_BASE_URL").replace(/\/$/, "");
  const [names] = decodeDotenvJsonList(process.env.TAIGA_SYNC_PROJECTS_JSON, "TAIGA_SYNC_PROJECTS_JSON");
  const stamp = String(Date.now());
  const own = ({ subject }) => subject.endsWith(stamp);
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const right = await openTaiga(context, address);
    const project = await send(right, "GET", `/api/v1/projects/by_slug?slug=${names.taiga}`);
    const taiga = {
      page: right,
      stories: () => send(right, "GET", `/api/v1/userstories?project=${project.id}`),
      story: (id) => send(right, "GET", `/api/v1/userstories/${id}`),
      add: (subject) => send(right, "POST", "/api/v1/userstories", { project: project.id, subject }),
      change: (id, version, fields) => send(right, "PATCH", `/api/v1/userstories/${id}`, { version, ...fields }),
      comments: async (id) => (await send(right, "GET", `/api/v1/history/userstory/${id}?type=comment`)).map(({ comment }) => comment),
      statusId: (name) => project.us_statuses.find((status) => status.name === name).id,
      addressOf: (ref) => `${address}/project/${names.taiga}/us/${ref}`,
    };
    await withProject(page, names.openproject, async (left) => {
      const types = await left.elements(`/api/v3/projects/${names.openproject}/types`);
      const openproject = {
        ...left,
        stories: left.items,
        story: left.item,
        add: (subject) =>
          send(left.page, "POST", `/api/v3/projects/${names.openproject}/work_packages`, {
            subject,
            _links: { type: types.find((type) => type.name === "User story")._links.self },
          }),
        comments: async (id) => (await left.elements(`/api/v3/work_packages/${id}/activities`)).map(({ comment }) => comment.raw),
      };
      try {
        await work({ openproject, taiga, stamp });
      } finally {
        await cleanUp("the user stories", async () =>
          removeAll(right, (await taiga.stories()).filter(own).map(({ id }) => `/api/v1/userstories/${id}`)),
        );
        await left.clear(own);
      }
    });
    await gotoOnion(right, address);
    await right.locator("nav.navbar [tg-dropdown-user]").first().hover({ timeout: resolveTimeout(60_000) });
    await inAppLogout(right);
    await assertUnauthenticatedLanding(right, address);
  } finally {
    await context.close();
  }
}

test("taiga sync: a person changes a user story in one application and finds it in the other", async ({ browser, page }) => {
  await withBoth({ browser, page }, async ({ openproject, taiga, stamp }) => {
    await test.step("a story of Taiga arrives in OpenProject, and its next status follows", async () => {
      const title = `From Taiga ${stamp}`;
      const story = await taiga.add(title);
      const copy = await arrives(openproject.stories, (entry) => entry.subject === title, "OpenProject shows the story of Taiga");
      await gotoOnion(openproject.page, openproject.addressOf(copy.id));
      await expect(openproject.page.locator("body")).toContainText(title, { timeout: resolveTimeout(60_000) });
      await taiga.change(story.id, story.version, { status: taiga.statusId("In progress") });
      await arrives(
        openproject.stories,
        (entry) => entry.id === copy.id && entry._links.status.title === "In progress",
        "OpenProject shows the new status of the story of Taiga",
      );
    });

    await test.step("a story of OpenProject arrives in Taiga, and its next status follows", async () => {
      const title = `From OpenProject ${stamp}`;
      const made = await openproject.add(title);
      const copy = await arrives(taiga.stories, (entry) => entry.subject === title, "Taiga shows the story of OpenProject");
      await gotoOnion(taiga.page, taiga.addressOf(copy.ref));
      await expect(taiga.page.locator("body")).toContainText(title, { timeout: resolveTimeout(60_000) });
      await openproject.change(made.id, made.lockVersion, openproject.status("In progress"));
      await arrives(
        taiga.stories,
        (entry) => entry.id === copy.id && entry.status === taiga.statusId("In progress"),
        "Taiga shows the new status of the story of OpenProject",
      );
    });

    await test.step("no change of the sync comes back as another story", async () => {
      const own = (list) => list.map(({ subject }) => subject).filter((subject) => subject.endsWith(stamp)).sort();
      const expected = [`From OpenProject ${stamp}`, `From Taiga ${stamp}`];
      expect(own(await openproject.stories())).toEqual(expected);
      expect(own(await taiga.stories())).toEqual(expected);
    });
  });
});

test("taiga sync: two people change the same title, the later one stands and the other one is kept as a comment", async ({ browser, page }) => {
  await withBoth({ browser, page }, async ({ openproject, taiga, stamp }) => {
    const title = `Contested ${stamp}`;
    const right = await taiga.add(title);
    const left = await arrives(openproject.stories, (entry) => entry.subject === title, "OpenProject shows the story of Taiga");
    let round = 0;
    let early;
    let late;

    await test.step("both titles change before the sync sees one of them", async () => {
      await expect(async () => {
        round += 1;
        early = `Early ${round} ${stamp}`;
        late = `Late ${round} ${stamp}`;
        const { lockVersion } = await openproject.story(left.id);
        const { version } = await taiga.story(right.id);
        await openproject.change(left.id, lockVersion, { subject: early });
        await taiga.change(right.id, version, { subject: late });
      }).toPass({ timeout: resolveTimeout(SYNC_WAIT) });
    });

    await test.step("the later title stands in both applications", async () => {
      await arrives(openproject.stories, (entry) => entry.id === left.id && entry.subject === late, "OpenProject shows the later title");
      expect((await taiga.story(right.id)).subject).toBe(late);
    });

    await test.step("both applications show the other title as a comment", async () => {
      const holds = (comments) => comments.filter((comment) => comment.startsWith("Both applications changed the title") && comment.includes(early));
      expect(holds(await openproject.comments(left.id))).toHaveLength(1);
      expect(holds(await taiga.comments(right.id))).toHaveLength(1);
      await gotoOnion(taiga.page, taiga.addressOf(right.ref));
      await expect(taiga.page.locator("body")).toContainText(early, { timeout: resolveTimeout(60_000) });
    });
  });
});
