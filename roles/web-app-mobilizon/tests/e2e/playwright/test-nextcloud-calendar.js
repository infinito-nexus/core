const { test, expect, request } = require("@playwright/test");

const { decodeDotenvJsonList, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const { adminPassword, adminUsername, base, ensureGroup, graphql, removeEvents, signIn, signOut } = require("./_account");

const CALENDAR_WAIT = 480_000;
const DAY = 86_400_000;

test.use({ ignoreHTTPSErrors: true });

test("nextcloud calendar: a public event of the group shows up, an event for people with the link does not", async ({ page }) => {
  skipUnlessServiceEnabled("nextcloud");
  test.skip(process.env.NEXTCLOUD_CALENDAR_ENABLED !== "true", "NEXTCLOUD_CALENDAR_ENABLED is not true");
  test.setTimeout(resolveTimeout(CALENDAR_WAIT + 180_000));
  const [wanted] = decodeDotenvJsonList(process.env.NEXTCLOUD_CALENDAR_GROUPS_JSON, "NEXTCLOUD_CALENDAR_GROUPS_JSON");
  const nextcloud = normalizeBaseUrl(requireDotenvValue(process.env.NEXTCLOUD_BASE_URL, "NEXTCLOUD_BASE_URL"));
  const stamp = Date.now();
  const title = `Town meeting ${stamp}`;
  const hidden = `Meeting of the board ${stamp}`;
  const events = [];

  try {
    await test.step("the administrator plans two events for the group and renames one", async () => {
      await signIn(page);
      const { loggedPerson } = await graphql(page, "{ loggedPerson { id } }");
      const group = await ensureGroup(page, wanted.group, wanted.name);
      const plan = async (name, visibility) => {
        const made = await graphql(
          page,
          "mutation($actor: ID!, $group: ID!, $title: String!, $beginsOn: DateTime!, $visibility: EventVisibility!) { createEvent(organizerActorId: $actor, attributedToId: $group, title: $title, beginsOn: $beginsOn, description: $title, visibility: $visibility) { id } }",
          { actor: loggedPerson.id, group, title: name, beginsOn: new Date(stamp + 7 * DAY).toISOString(), visibility },
        );
        events.push(made.createEvent.id);
        return made.createEvent.id;
      };
      await plan(hidden, "UNLISTED");
      const event = await plan(`Meeting ${stamp}`, "PUBLIC");
      await graphql(page, "mutation($event: ID!, $title: String!) { updateEvent(eventId: $event, title: $title) { id } }", { event, title });
    });

    await test.step("the feed of the group names the public event only", async () => {
      const answer = await page.request.get(`${base}/@${wanted.group}/feed/ics`);
      expect(answer.ok(), "the feed is open for everybody").toBe(true);
      const feed = await answer.text();
      expect(feed).toContain(title);
      expect(feed).not.toContain(hidden);
    });

    await test.step("the calendar of the account in Nextcloud shows it", async () => {
      const account = await request.newContext({
        ignoreHTTPSErrors: true,
        extraHTTPHeaders: {
          Authorization: `Basic ${Buffer.from(`${adminUsername}:${adminPassword}`).toString("base64")}`,
          "X-NC-CalDAV-Webcal-Caching": "On",
        },
      });
      const address = `${nextcloud}/remote.php/dav/calendars/${adminUsername}/${encodeURIComponent(wanted.name)}?export`;
      let calendar = "";
      await expect
        .poll(
          async () => {
            const answer = await account.get(address);
            calendar = await answer.text();
            return answer.ok() && calendar.includes(title);
          },
          { timeout: resolveTimeout(CALENDAR_WAIT), intervals: [resolveTimeout(15_000)], message: "Nextcloud reads the feed on its own" },
        )
        .toBe(true);
      expect(calendar).not.toContain(hidden);
      await account.dispose();
    });
  } finally {
    await test.step("no event stays behind", () => removeEvents(page, events));
  }

  await signOut(page);
});
