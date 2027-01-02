const { randomUUID } = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { apiFetchOnion } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { resolveTimeout } = require("./timeouts");
const shared = require("./_shared");

const STREAM = "/wazuh-events-v5-applications";
const LINE = "Failed password for bob from an address of the test";
const SHOWN = { "203.0.113.77": "203.0.113.x", "2001:db8:1:2::/64": "2001:db8:x/64" };

async function askIndexer(page, path, data) {
  const query = new URLSearchParams({ path, method: "POST" });
  const answer = await apiFetchOnion(page.request, `${shared.env.appBaseUrl}/api/console/proxy?${query}`, {
    method: "POST",
    headers: { "osd-xsrf": "true", "Content-Type": "application/json" },
    data,
    timeout: resolveTimeout(60_000),
  });
  const text = await answer.text();
  expect(answer.ok(), `${path} answers ${answer.status()}: ${text.slice(0, 500)}`).toBe(true);
  return JSON.parse(text);
}

async function found(page, id, ...clauses) {
  const filter = [{ ids: { values: [id] } }, ...clauses];
  const answer = await askIndexer(page, `${STREAM}/_search`, { query: { bool: { filter } } });
  return answer.hits.hits.map((hit) => hit._source);
}

async function signedIn(browser, username, password, fn) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    const page = await context.newPage();
    await shared.wazuhLoginViaOidc(page, shared.env.appBaseUrl, username, password);
    return await fn(page);
  } finally {
    await context.close().catch(() => {});
  }
}

function asBiber(browser, role, fn) {
  return shared.withBiberInGroup(browser, `${shared.env.rbacGroupPathPrefix}${role}`, () =>
    signedIn(browser, shared.env.biberUsername, shared.env.biberPassword, fn),
  );
}

async function removeEvents(page, action) {
  const query = { term: { "event.action": action } };
  let deadline;
  try {
    await Promise.race([
      askIndexer(page, `${STREAM}/_delete_by_query?refresh=true`, { query }),
      new Promise((_, reject) => {
        deadline = setTimeout(() => reject(new Error("the deadline of the cleanup passed")), resolveTimeout(60_000));
      }),
    ]);
  } catch (err) {
    console.warn(`The events ${action} stay in Wazuh: ${err.message}`);
  } finally {
    clearTimeout(deadline);
  }
}

exports.register = function () {
  test("rbac: an analyst reads an event in full, an auditor without line, name and whole address", async ({ browser }) => {
    skipUnlessServiceEnabled("sso");
    test.setTimeout(resolveTimeout(600_000)); // slowest step: two group changes in Keycloak, each with a sign-in of its own
    await signedIn(browser, shared.env.adminUsername, shared.env.adminPassword, async (administrator) => {
      const action = `rbac-test-${randomUUID()}`;
      const written = {};
      try {
        for (const address of Object.keys(SHOWN)) {
          const event = {
            "@timestamp": new Date().toISOString(),
            event: { kind: "event", action },
            message: LINE,
            service: { name: "web-app-wazuh" },
            source: { address },
            user: { name: "bob" },
          };
          written[address] = (await askIndexer(administrator, `${STREAM}/_doc?refresh=true`, event))._id;
        }

        await asBiber(browser, "security-analyst", async (page) => {
          for (const [address, id] of Object.entries(written)) {
            const [event] = await found(page, id);
            expect(event, "an analyst MUST read the event").toMatchObject({
              message: LINE,
              source: { address },
              user: { name: "bob" },
            });
          }
        });

        await asBiber(browser, "readonly-auditor", async (page) => {
          for (const [address, id] of Object.entries(written)) {
            const [event] = await found(page, id);
            expect(event, "an auditor MUST read the event").toMatchObject({
              event: { action },
              service: { name: "web-app-wazuh" },
              source: { address: SHOWN[address] },
            });
            expect(event, "an auditor MUST NOT read the line").not.toHaveProperty("message");
            expect(event, "an auditor MUST NOT read the name").not.toHaveProperty("user");
            for (const clause of [
              { term: { "source.address": address } },
              { prefix: { "source.address": address.slice(0, -1) } },
              { term: { "user.name": "bob" } },
              { match_phrase: { message: LINE } },
            ]) {
              expect(
                await found(page, id, clause),
                `an auditor MUST NOT find the event by a value that is hidden: ${JSON.stringify(clause)}`,
              ).toEqual([]);
            }
          }
        });
      } finally {
        await removeEvents(administrator, action);
      }
    });
  });
};
