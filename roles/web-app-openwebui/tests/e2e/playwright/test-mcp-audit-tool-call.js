const { randomUUID } = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const { skipUnlessServiceEnabled } = require("./service-gating");

const LEAVE_DEADLINE_MS = resolveTimeout(30_000);

async function adminSession(page, shared) {
  await shared.signInViaDashboardOidc(page, shared.env.adminUsername, shared.env.adminPassword, "administrator");
  const token = await page.evaluate(() => window.localStorage.getItem("token"));
  expect(token, "OpenWebUI must store a session token after login").toBeTruthy();
  return { base: shared.env.openwebuiBaseUrl.replace(/\/+$/, ""), headers: { Authorization: `Bearer ${token}` } };
}

async function grantGroupId(page, session, server) {
  const response = await page.request.get(`${session.base}/api/v1/configs/tool_servers`, { headers: session.headers });
  expect(response.ok(), `the administrator must read the tool-server config (HTTP ${response.status()})`).toBeTruthy();
  const connection = ((await response.json())?.TOOL_SERVER_CONNECTIONS || []).find(
    (entry) => entry?.type === "mcp" && entry?.info?.id === server,
  );
  expect(connection, `${server} is the audit target, so it must be a configured MCP tool server`).toBeTruthy();
  const groupId = (connection.config?.access_grants || [])[0]?.principal_id;
  expect(groupId, `${server} must name the group its access grant points at`).toBeTruthy();
  return groupId;
}

async function sessionUserId(page, session) {
  const response = await page.request.get(`${session.base}/api/v1/auths/`, { headers: session.headers });
  expect(response.ok(), `the session endpoint must answer (HTTP ${response.status()})`).toBeTruthy();
  const id = (await response.json())?.id;
  expect(id, "OpenWebUI must report the id of the signed-in user").toBeTruthy();
  return id;
}

async function isMember(page, session, groupId, userId) {
  const response = await page.request.post(`${session.base}/api/v1/groups/id/${groupId}/users`, {
    headers: session.headers,
  });
  expect(response.ok(), `the administrator must list the members of ${groupId} (HTTP ${response.status()})`).toBeTruthy();
  return (await response.json()).some((member) => member?.id === userId);
}

async function setMembership(page, session, groupId, userId, action) {
  const response = await page.request.post(`${session.base}/api/v1/groups/id/${groupId}/users/${action}`, {
    headers: session.headers,
    data: { user_ids: [userId] },
  });
  expect(response.ok(), `the administrator must ${action} itself in ${groupId} (HTTP ${response.status()})`).toBeTruthy();
}

exports.register = function (shared) {
  test("administrator: one native chat on the stub model calls the audit target's tool", async ({ page }) => {
    skipUnlessServiceEnabled("mcp");
    skipUnlessServiceEnabled("sso");
    test.skip(
      !shared.env.mcpAuditServer,
      "MCP_AUDIT_SERVER is empty: lookup('mcp_ui_audit_target') found no stub model or no adapter provider admitting Open WebUI",
    );
    expect(shared.env.mcpAuditModel, "MCP_AUDIT_MODEL must name the stub model whenever an audit target is set").toBeTruthy();
    test.setTimeout(resolveTimeout(240_000)); // slowest sub-step: the streamed chat, up to 180 s

    const server = shared.env.mcpAuditServer;
    const session = await adminSession(page, shared);
    const groupId = await grantGroupId(page, session, server);
    const adminId = await sessionUserId(page, session);
    const joined = !(await isMember(page, session, groupId, adminId));
    try {
      if (joined) {
        await setMembership(page, session, groupId, adminId, "add");
      }
      const chat = await page.request.post(`${session.base}/api/chat/completions`, {
        headers: session.headers,
        data: {
          model: shared.env.mcpAuditModel,
          messages: [{ role: "user", content: "Call your tool once." }],
          tool_ids: [`server:mcp:${server}`],
          params: { function_calling: "native" },
          parent_id: null,
          id: randomUUID(),
          stream: true,
        },
        timeout: resolveTimeout(180_000),
        failOnStatusCode: false,
      });
      expect(
        chat.status(),
        `the chat on ${shared.env.mcpAuditModel} with ${server}'s tools must complete; the post-pass check then reads ${server}'s audit record for web-app-openwebui (body: ${(await chat.text()).slice(0, 200)})`,
      ).toBe(200);
    } finally {
      if (joined) {
        await Promise.race([
          setMembership(page, session, groupId, adminId, "remove"),
          new Promise((_, reject) => setTimeout(() => reject(new Error("leave timed out")), LEAVE_DEADLINE_MS)),
        ]).catch((err) => console.warn(`${shared.env.adminUsername} may still be in ${groupId}: ${err}`));
      }
    }
  });
};
