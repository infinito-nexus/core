const { test, expect } = require("@playwright/test");

const { decodeDotenvQuotedValue, gotoOnion, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { keycloakAdminCreateUser, keycloakAdminDeleteUser, keycloakAdminUpdateUser, realmUsername } = require("./personas/utils/keycloak");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { SYNC_WAIT, arrives, cleanUp, removeAll, send, withProject } = require("./_sync");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

/**
 * The group is made by a person, never by the deploy, so the test does here what the page tells an administrator to do.
 *
 * @param {object} openproject
 * @param {string} project its identifier
 * @param {string} name of the group
 * @param {string[]} made receives the address of everything that is made here
 */
async function letTheGroupIn({ page, elements }, project, name, made) {
  const add = async (path, values) => {
    const entry = await send(page, "POST", path, values);
    made.push(entry._links.self.href);
    return entry;
  };
  const groups = await elements("/api/v3/groups?pageSize=200");
  const group = groups.find((entry) => entry.name === name) ?? (await add("/api/v3/groups", { name, _links: { members: [] } }));
  const roles = await elements("/api/v3/roles?pageSize=200");
  const { id } = await send(page, "GET", `/api/v3/projects/${project}`);
  const filters = encodeURIComponent(JSON.stringify([{ project: { operator: "=", values: [String(id)] } }]));
  const members = await elements(`/api/v3/memberships?pageSize=200&filters=${filters}`);
  if (!members.some(({ _links }) => _links.principal.href === group._links.self.href)) {
    await add("/api/v3/memberships", {
      _links: {
        principal: group._links.self,
        project: { href: `/api/v3/projects/${id}` },
        roles: [roles.find((role) => role.name === "Member")._links.self],
      },
    });
  }
}

test("people sync: a new account gives a list for the start, a locked one a list for the hand-over", async ({ page, request }) => {
  skipUnlessServiceEnabled("nodered");
  skipUnlessServiceEnabled("sso");
  test.skip(process.env.PEOPLE_SYNC_ENABLED !== "true", "PEOPLE_SYNC_ENABLED is not true");
  test.setTimeout(resolveTimeout(5 * SYNC_WAIT)); // slowest step: waiting until a run of the sync makes a list
  const { project, group, lists } = JSON.parse(decodeDotenvQuotedValue(process.env.PEOPLE_SYNC_SETTINGS_JSON));
  const keycloak = [
    request,
    normalizeBaseUrl(requireDotenvValue(process.env.KEYCLOAK_BASE_URL, "KEYCLOAK_BASE_URL")),
    decodeDotenvQuotedValue(process.env.KEYCLOAK_REALM_NAME),
  ];
  const access = [
    decodeDotenvQuotedValue(process.env.SUPER_ADMIN_USERNAME),
    decodeDotenvQuotedValue(process.env.SUPER_ADMIN_PASSWORD),
    {
      adminRealm: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_REALM),
      adminClientId: decodeDotenvQuotedValue(process.env.KEYCLOAK_ADMIN_CLI_CLIENT_ID),
    },
  ];
  const username = realmUsername("comes");
  const person = {
    username,
    email: `${username}@example.org`,
    firstName: "Givenname",
    lastName: "Familyname",
    password: `${realmUsername("start")}-${realmUsername("start")}-A1`,
  };

  await withProject(page, project.identifier, async (openproject) => {
    const made = [];
    let account;
    const named = (text) => text.replaceAll("{account}", username);

    const complete = async ({ title, tasks }) => {
      const list = await arrives(openproject.items, (entry) => entry.subject === named(title), `OpenProject shows ${named(title)}`);
      const below = async () => (await openproject.items()).filter(({ _links }) => _links.parent.href === list._links.self.href);
      const subjects = async () => (await below()).map(({ subject }) => subject).sort();
      await expect.poll(subjects, { timeout: resolveTimeout(SYNC_WAIT) }).toEqual(tasks.map(named).sort());
      const texts = JSON.stringify([list, ...(await below())]);
      expect(texts).not.toMatch(/Givenname|Familyname|example\.org/);
      return list;
    };

    try {
      await letTheGroupIn(openproject, project.identifier, group, made);
      account = await keycloakAdminCreateUser(...keycloak, person, ...access);

      await test.step("the new account has one list for the start with its name alone", async () => {
        const list = await complete(lists.start);
        await gotoOnion(openproject.page, openproject.addressOf(list.id));
        await expect(openproject.page.locator("body")).toContainText(named(lists.start.title), { timeout: resolveTimeout(60_000) });
      });

      await test.step("the locked account has one list for the hand-over", async () => {
        await keycloakAdminUpdateUser(...keycloak, account, { enabled: false }, ...access);
        await complete(lists.end);
        const titles = (await openproject.items()).map(({ subject }) => subject);
        expect(titles.filter((title) => [named(lists.start.title), named(lists.end.title)].includes(title))).toHaveLength(2);
      });
    } finally {
      if (account) await cleanUp("the account", () => keycloakAdminDeleteUser(...keycloak, account, ...access));
      await openproject.clear(({ subject }) => subject.includes(username));
      await cleanUp("the group", () => removeAll(openproject.page, made.toReversed()));
    }
  });
});
