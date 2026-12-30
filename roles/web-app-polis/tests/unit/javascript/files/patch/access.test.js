// covers: roles/web-app-polis/files/patch/access.patch roles/web-app-polis/tests/unit/javascript/files/patch/_patched.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { patched, run } = require("./_patched");

const USER = "/roles/web-app-polis/user";
const ADMINISTRATOR = "/roles/web-app-polis/administrator";
const SETTINGS = {
  POLIS_GROUPS_CLAIM: "groups",
  POLIS_USER_GROUP: USER,
  POLIS_ADMINISTRATOR_GROUP: ADMINISTRATOR,
  POLIS_PARTICIPATION: "guest",
};

/**
 * Args:
 *   settings: the environment of the server.
 *
 * Returns:
 *   The access rules.
 */
function load(settings) {
  return run(
    patched("access.patch", "server/src/auth/access.ts"),
    {
      process: { env: settings },
      failJson: (res, status, code) => ({ res, status, code }),
    },
    ["isAdministratorAccount", "isMember", "rememberAccount", "requireAdministrator", "verifiedAccountsOnly"],
  );
}

test("only the two groups of the role make an account a member", () => {
  const { isMember } = load(SETTINGS);
  assert.equal(isMember({ groups: [USER] }), true);
  assert.equal(isMember({ groups: [ADMINISTRATOR] }), true);
  for (const claims of [
    undefined,
    {},
    { groups: [] },
    { groups: USER },
    { groups: ["/roles/web-app-decidim/user"] },
    { groups: [`${USER}/nested`] },
    { roles: [USER] },
  ]) {
    assert.equal(isMember(claims), false, JSON.stringify(claims));
  }
});

test("only an administrator passes the check in front of a new conversation", () => {
  const { requireAdministrator } = load(SETTINGS);
  const ask = (oidcUser) => requireAdministrator({ p: { oidcUser } }, "answer", () => "passed");
  assert.equal(ask({ groups: [ADMINISTRATOR] }), "passed");
  for (const claims of [undefined, {}, { groups: [USER] }]) {
    assert.deepEqual(
      ask(claims),
      { res: "answer", status: 403, code: "polis_err_administrators_only" },
      JSON.stringify(claims),
    );
  }
});

test("the setting decides whether guests are turned away", () => {
  assert.equal(load(SETTINGS).verifiedAccountsOnly, false);
  assert.equal(load({ ...SETTINGS, POLIS_PARTICIPATION: "verified" }).verifiedAccountsOnly, true);
});

test("the server does not start with an unknown or a missing setting", () => {
  assert.throws(() => load({ ...SETTINGS, POLIS_PARTICIPATION: "anonymous" }), /guest or verified/);
  for (const name of Object.keys(SETTINGS)) {
    assert.throws(() => load({ ...SETTINGS, [name]: "" }), new RegExp(`${name} must be set`));
  }
});

test("an account manages conversations only while its token names the administrator group", () => {
  const { isAdministratorAccount, rememberAccount } = load(SETTINGS);
  assert.equal(isAdministratorAccount(7), false);
  const exp = Date.now() / 1000 + 60;
  rememberAccount(7, { groups: [ADMINISTRATOR], exp });
  assert.equal(isAdministratorAccount(7), true);
  assert.equal(isAdministratorAccount(8), false);
  assert.equal(isAdministratorAccount(undefined), false);
  rememberAccount(7, { groups: [USER], exp });
  assert.equal(isAdministratorAccount(7), false);
});

test("the right of an administrator ends with the token, even if the account never comes back", () => {
  const { isAdministratorAccount, rememberAccount } = load(SETTINGS);
  rememberAccount(7, { groups: [ADMINISTRATOR], exp: Date.now() / 1000 - 1 });
  assert.equal(isAdministratorAccount(7), false);
  rememberAccount(8, { groups: [ADMINISTRATOR] });
  assert.equal(isAdministratorAccount(8), false);
});

/**
 * Args:
 *   participation: the value of `POLIS_PARTICIPATION`.
 *   request: `{ method, token, optional, query, body }`; the token is one of the names below.
 *
 * Returns:
 *   Whether the server looks at the token or treats the request as a guest's.
 */
function acceptsToken(participation, { token, optional, ...request }) {
  const claims = { member: { groups: [USER] }, stranger: { groups: [] } };
  const { isMember, verifiedAccountsOnly } = load({ ...SETTINGS, POLIS_PARTICIPATION: participation });
  const [, source] = patched("access.patch", "server/src/auth/hybrid-jwt.ts").match(
    /(function _mayActAsGuest[\s\S]*?)\/\*\*/,
  );
  const { _acceptedAuthorization } = run(
    source,
    { isMember, verifiedAccountsOnly, _isOidcJWT: (name) => name in claims, jwt: { decode: (name) => claims[name] } },
    ["_acceptedAuthorization"],
  );
  const headers = { authorization: `Bearer ${token}` };
  return _acceptedAuthorization({ ...request, headers }, optional) !== undefined;
}

const CONVERSATION = { conversation_id: "2demo" };

test("an account outside the groups counts as a guest exactly where a guest is enough", () => {
  const read = { method: "GET", token: "stranger", optional: true, query: CONVERSATION };
  const vote = { method: "POST", token: "stranger", optional: true, body: CONVERSATION };
  assert.equal(acceptsToken("guest", read), false);
  assert.equal(acceptsToken("guest", vote), false);
  assert.equal(acceptsToken("verified", read), false);
  assert.equal(acceptsToken("verified", { ...read, query: { report_id: "r2demo" } }), false);
  assert.equal(acceptsToken("verified", vote), true);
  assert.equal(acceptsToken("guest", { ...vote, optional: false }), true);
  assert.equal(acceptsToken("guest", { ...vote, token: "member" }), true);
});

test("an account outside the groups stays refused where no conversation is named", () => {
  assert.equal(acceptsToken("guest", { method: "GET", token: "stranger", optional: true, query: {} }), true);
});

test("the token of a guest counts only while guests may take part", () => {
  const vote = { method: "POST", token: "guest", optional: true, body: CONVERSATION };
  assert.equal(acceptsToken("guest", vote), true);
  assert.equal(acceptsToken("verified", vote), false);
});

const ZID = 5;
const SECOND_ADMINISTRATOR = 7;
const FORMER_ADMINISTRATOR = 8;
const GUEST = 9;

/**
 * Returns:
 *   The check of an account, after the creator of the conversation lost the administrator group.
 */
function administratorCheck() {
  const { isAdministratorAccount, rememberAccount } = load(SETTINGS);
  const exp = Date.now() / 1000 + 60;
  rememberAccount(SECOND_ADMINISTRATOR, { groups: [ADMINISTRATOR], exp });
  rememberAccount(FORMER_ADMINISTRATOR, { groups: [ADMINISTRATOR], exp });
  rememberAccount(FORMER_ADMINISTRATOR, { groups: [USER], exp });
  return isAdministratorAccount;
}

/**
 * Args:
 *   file: the path of a file the patch changes.
 *   pattern: what to take from it.
 *
 * Returns:
 *   Every matching piece of the patched file.
 */
function pieces(file, pattern) {
  const found = patched("access.patch", file).match(pattern);
  assert.ok(found, `${file} has no ${pattern}`);
  return found;
}

test("the server names an account moderator of a conversation exactly if it is an administrator", () => {
  const isAdministratorAccount = administratorCheck();
  for (const file of ["server/src/server-helpers.ts", "server/src/routes/conversations.ts"]) {
    const [statement] = pieces(file, /conv\.is_mod =[^;]*;/);
    const isModerator = (uid) => {
      const conv = { owner: FORMER_ADMINISTRATOR, is_owner: uid === FORMER_ADMINISTRATOR };
      return run(statement, { conv, isAdministratorAccount, uid }, ["conv"]).conv.is_mod;
    };
    assert.equal(isModerator(SECOND_ADMINISTRATOR), true, file);
    assert.equal(isModerator(FORMER_ADMINISTRATOR), false, file);
    assert.equal(isModerator(GUEST), false, file);
    assert.equal(isModerator(undefined), false, file);
  }
});

test("the list holds every conversation for an administrator and only their own for everybody else", () => {
  const isAdministratorAccount = administratorCheck();
  const [, statement] = pieces("server/src/routes/conversations.ts", /else \{\n\s*(orClauses = [^;]*;)/);
  const conversations = [
    { zid: 1, owner: SECOND_ADMINISTRATOR },
    { zid: 2, owner: FORMER_ADMINISTRATOR },
    { zid: 3, owner: FORMER_ADMINISTRATOR, is_draft: true },
  ];
  const sql_conversations = {
    zid: { isNotNull: () => ({ zid }) => zid !== null },
    owner: { equals: (uid) => ({ owner }) => owner === uid },
  };
  const listed = (uid) =>
    conversations
      .filter(run(`let orClauses;\n${statement}`, { isAdministratorAccount, sql_conversations, uid }, ["orClauses"]).orClauses)
      .map(({ zid }) => zid);
  assert.deepEqual(listed(SECOND_ADMINISTRATOR), [1, 2, 3]);
  assert.deepEqual(listed(FORMER_ADMINISTRATOR), [2, 3]);
  assert.deepEqual(listed(GUEST), []);
  assert.deepEqual(listed(undefined), []);
});

test("the administration page lists what the account may manage", () => {
  const [statement] = pieces(
    "client-admin/src/components/conversations-and-account/Conversations.js",
    /if \(location\.pathname !== [\s\S]*?\n {4}\}/,
  );
  const isListed = (c) => run(`let include = true;\n${statement}`, { location: { pathname: "/" }, c }, ["include"]).include;
  assert.equal(isListed({ is_owner: false, is_mod: true }), true);
  assert.equal(isListed({ is_owner: true, is_mod: false }), false);
});

/**
 * Args:
 *   body: the start of a request handler, up to its first query.
 *   uid: the account that asks.
 *
 * Returns:
 *   `{ refused, asked }`: the refusals and the parameters of the queries.
 */
function attempt(body, uid) {
  const refused = [];
  const asked = [];
  const query = (_sql, params) => asked.push([...params]);
  run(
    `(function (req, res) {\n${body}\n})({ p: { uid, zid } }, {});`,
    {
      failJson: (_res, status) => refused.push(status),
      isAdministratorAccount: administratorCheck(),
      isPolisDev: () => false,
      pg: { query, queryP: query, query_readOnly: query },
      uid,
      zid: ZID,
    },
    [],
  );
  return { refused, asked };
}

test("only an administrator closes, reopens or invites to a conversation or reads who took part, whoever created it", () => {
  const changes = pieces("server/src/routes/conversations.ts", /(let|const) q = [\s\S]*?pg\.queryP\(q, params\)/g);
  assert.equal(changes.length, 2);
  const [invitation] = pieces("server/src/server.ts", /const generateShortUrl = [\s\S]*?\[[^\]]*\],/);
  const [, invitations] = pieces("server/src/server.ts", /\n {2}\) \{\n([\s\S]*?pg\.query_readOnly\([\s\S]*?\[[^\]]*\],)/);
  const [check] = pieces("server/src/routes/participation.ts", /if \([^\n]*\) \{\n\s*failJson\(res, 403[\s\S]*?\n {6}\}/);
  const participation = `const info = { owner: ${FORMER_ADMINISTRATOR} };\n${check}\npg.query("", [zid]);`;
  for (const body of [...changes, `${invitation} () => {});`, `${invitations} () => {});`, participation]) {
    assert.deepEqual(attempt(body, SECOND_ADMINISTRATOR), { refused: [], asked: [[ZID]] }, body);
    assert.deepEqual(attempt(body, FORMER_ADMINISTRATOR), { refused: [403], asked: [] }, body);
    assert.deepEqual(attempt(body, GUEST), { refused: [403], asked: [] }, body);
  }
});

test("only an administrator changes the questions about participants, whoever created the conversation", () => {
  const [source] = pieces("server/src/utils/common.ts", /function isConversationOwner[\s\S]*?\n\}/);
  const { isConversationOwner } = run(source, { isAdministratorAccount: administratorCheck() }, ["isConversationOwner"]);
  const isRefused = (uid) => {
    const answers = [];
    isConversationOwner(ZID, uid, (error) => answers.push(Boolean(error)));
    assert.equal(answers.length, 1);
    return answers[0];
  };
  assert.equal(isRefused(SECOND_ADMINISTRATOR), false);
  assert.equal(isRefused(FORMER_ADMINISTRATOR), true);
  assert.equal(isRefused(undefined), true);
});

test("only an administrator imports votes or starts an analysis, whoever created the conversation", () => {
  const [body] = pieces("server/src/routes/delphi/generationOwner.ts", /if \(!Array[\s\S]*?(?=\n\}\n)/);
  const { mayStart } = run(
    `function mayStart(rows, caller) {\n${body}\n}`,
    { isAdministratorAccount: administratorCheck(), isSiteAdministrator: () => false, positiveId: Number },
    ["mayStart"],
  );
  const conversation = [{ owner: FORMER_ADMINISTRATOR }];
  assert.equal(mayStart(conversation, SECOND_ADMINISTRATOR), true);
  assert.equal(mayStart(conversation, FORMER_ADMINISTRATOR), false);
  assert.equal(mayStart([], SECOND_ADMINISTRATOR), false);
});

test("only an administrator stores a statement for a topic, whoever created the conversation", async () => {
  const [body] = pieces("server/src/routes/delphi/collectiveExchange.ts", /const rows = [\s\S]*?403,/);
  const { conversationOf } = run(
    `async function conversationOf(req, input) {\n${body});\nreturn rows[0].zid;\n}`,
    {
      fail: (status) => {
        throw new Error(status);
      },
      isAdministratorAccount: administratorCheck(),
      pg: {
        queryP_agentExchange: async (_sql, [, , owner = FORMER_ADMINISTRATOR]) =>
          owner === FORMER_ADMINISTRATOR ? [{ zid: ZID }] : [],
      },
    },
    ["conversationOf"],
  );
  assert.equal(await conversationOf({ p: { uid: SECOND_ADMINISTRATOR } }, {}), ZID);
  await assert.rejects(conversationOf({ p: { uid: FORMER_ADMINISTRATOR } }, {}), /403/);
});

test("only an administrator sets the sites that may embed a conversation or searches its participants", () => {
  const { requireAdministrator } = load(SETTINGS);
  for (const route of [
    /"\/api\/v3\/domainWhitelist",\n([\s\S]*?)need\(/,
    /"\/api\/v3\/query_participants_by_metadata",\n([\s\S]*?)need\(/,
  ]) {
    const [, steps] = pieces("server/app.ts", route);
    const { chain } = run(
      `const chain = [${steps}];`,
      { assignToP: null, hybridAuth: () => (_req, _res, next) => next(), requireAdministrator },
      ["chain"],
    );
    const passes = (oidcUser) => chain.every((step) => step({ p: { oidcUser } }, "answer", () => true) === true);
    assert.equal(passes({ groups: [ADMINISTRATOR] }), true, String(route));
    assert.equal(passes({ groups: [USER] }), false, String(route));
  }
});

test("the profiles of participants are for administrators, unless the conversation is open data", () => {
  const isAdministratorAccount = administratorCheck();
  const [statements] = pieces(
    "server/src/routes/participantsOfInterest.ts",
    /const (isOwner|isAllowed) = [\s\S]*?(?=\n\s*if \(isAllowed)/,
  );
  const isAllowed = (uid, is_data_open) => {
    const conv = { owner: FORMER_ADMINISTRATOR, is_data_open };
    const sandbox = { conv, isAdministratorAccount, isPolisDev: () => false, req: { p: { uid } }, uid };
    return run(statements, sandbox, ["isAllowed"]).isAllowed;
  };
  assert.equal(isAllowed(SECOND_ADMINISTRATOR, false), true);
  assert.equal(isAllowed(FORMER_ADMINISTRATOR, false), false);
  assert.equal(isAllowed(undefined, false), false);
  assert.equal(isAllowed(GUEST, true), true);
});

test("only an administrator looks up another account by its external id", () => {
  const isAdministratorAccount = administratorCheck();
  const [statement] = pieces("server/src/routes/users.ts", /const mayRead =[^;]*;/);
  const mayRead = (uid) => {
    const sandbox = { isAdministratorAccount, isPolisDev: () => false, owner_uid: FORMER_ADMINISTRATOR, record: { uid: GUEST }, uid };
    return run(statement, sandbox, ["mayRead"]).mayRead;
  };
  assert.equal(mayRead(SECOND_ADMINISTRATOR), true);
  assert.equal(mayRead(FORMER_ADMINISTRATOR), false);
  assert.equal(mayRead(GUEST), true);
});

test("the list of all reports is for administrators, whoever created the conversations", async () => {
  const [, statement] = pieces("server/src/routes/reports.ts", /else \{\n\s*(reportsPromise = [\s\S]*?;)\n {2}\}/);
  const reports = [{ owner: SECOND_ADMINISTRATOR }, { owner: FORMER_ADMINISTRATOR }];
  const queryP = async (_sql, params) => reports.filter(({ owner }) => !params.length || params[0] === owner);
  const listed = async (uid) => {
    const sandbox = { isAdministratorAccount: administratorCheck(), pg: { queryP }, uid };
    const { reportsPromise } = run(`let reportsPromise;\n${statement}`, sandbox, ["reportsPromise"]);
    return (await reportsPromise).length;
  };
  assert.equal(await listed(SECOND_ADMINISTRATOR), 2);
  assert.equal(await listed(FORMER_ADMINISTRATOR), 0);
  assert.equal(await listed(undefined), 0);
});

test("the administration page of a conversation opens for its moderators, not for its creator", () => {
  const [source] = pieces("client-admin/src/util/auth.js", /const checkConvoPermissions = [\s\S]*?\n\}/);
  const { checkConvoPermissions } = run(source, { isSuperAdmin: () => false }, ["checkConvoPermissions"]);
  assert.equal(checkConvoPermissions({}, { is_owner: false, is_mod: true }), true);
  assert.equal(checkConvoPermissions({}, { is_owner: true, is_mod: false }), false);
});
