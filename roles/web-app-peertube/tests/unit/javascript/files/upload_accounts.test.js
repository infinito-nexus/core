const assert = require("node:assert/strict");
const { afterEach, beforeEach, test } = require("node:test");

const { LEFT, MARKER, PeerTube, ROLE } = require("./upload_accounts/peertube");

const PINNED = "pinned-password";
const FILMS = {
  key: "films",
  username: "films",
  email: "films@example.test",
  password: PINNED,
  channel: "platform_films",
  quota: 1_000,
};

let peertube;
beforeEach(async () => {
  peertube = new PeerTube();
  await peertube.start();
});
afterEach(() => peertube.stop());

const nothing = { changed: [], problems: [] };
const writes = () => peertube.calls.filter((call) => !call.startsWith("GET "));

test("a listed account is created as a User with its channel, its limit and the pinned password", async () => {
  assert.deepEqual(await peertube.deploy([FILMS]), { changed: ["films created"], problems: [] });
  const { role, quota, channels, email } = peertube.named("films");
  assert.deepEqual({ role, quota, channels, email }, {
    role: ROLE.user,
    quota: FILMS.quota,
    channels: [FILMS.channel],
    email: FILMS.email,
  });
  assert.equal(peertube.signsIn("films", PINNED), true);
});

test("a second deploy without a change writes nothing and calls no sign-in", async () => {
  await peertube.deploy([FILMS]);
  assert.deepEqual(await peertube.deploy([FILMS]), nothing);
  assert.deepEqual(peertube.calls, ["GET /api/v1/users/1"]);
});

test("an empty list on a PeerTube without upload accounts calls nothing", async () => {
  peertube.add({ username: "somebody", password: "their-password" });
  assert.deepEqual(await peertube.deploy([]), nothing);
  assert.deepEqual(peertube.calls, []);
});

test("a changed password, limit and address reach the account, and only what changed is written", async () => {
  await peertube.deploy([FILMS]);
  const rotated = { ...FILMS, password: "rotated-password" };
  assert.deepEqual((await peertube.deploy([rotated])).changed, ["films updated: password"]);
  assert.equal(peertube.signsIn("films", PINNED), false);
  assert.equal(peertube.signsIn("films", "rotated-password"), true);
  const moved = { ...rotated, quota: 2_000, email: "films@example.org" };
  assert.deepEqual((await peertube.deploy([moved])).changed, ["films updated: email, videoQuota"]);
  assert.equal(peertube.named("films").quota, 2_000);
  assert.deepEqual(await peertube.deploy([moved]), nothing);
});

test("an account that left the list is blocked once, keeps existing and signs in again after its return", async () => {
  await peertube.deploy([FILMS]);
  assert.deepEqual((await peertube.deploy([])).changed, ["films blocked"]);
  assert.equal(peertube.signsIn("films", PINNED), false);
  assert.deepEqual(await peertube.deploy([]), nothing);
  assert.equal(peertube.accounts.length, 1);
  assert.deepEqual((await peertube.deploy([FILMS])).changed, ["films unblocked"]);
  assert.equal(peertube.signsIn("films", PINNED), true);
});

test("a stranger is never blocked, not even when the list writes the name as a number", async () => {
  peertube.add({ username: "2026", password: "their-password" });
  await peertube.deploy([{ ...FILMS, username: 2026 }]);
  assert.equal(peertube.signsIn("2026", "their-password"), true);
});

test("an upload account somebody handed to the sign-in plugin is left alone after it left the list", async () => {
  peertube.add({ username: "films", pluginAuth: "peertube-plugin-auth-openid-connect", marker: MARKER });
  assert.deepEqual(await peertube.deploy([]), nothing);
  assert.equal(peertube.named("films").blocked, false);
});

test("a returning account has the new password before it can sign in again", async () => {
  await peertube.deploy([FILMS]);
  await peertube.deploy([]);
  await peertube.deploy([{ ...FILMS, password: "rotated-password" }]);
  assert.deepEqual(writes(), ["PUT /api/v1/users/1", "POST /api/v1/users/1/unblock"]);
});

test("an account an administrator blocked stays blocked and is named", async () => {
  await peertube.deploy([FILMS]);
  Object.assign(peertube.named("films"), { blocked: true, blockedReason: "stolen password" });
  assert.deepEqual(await peertube.deploy([FILMS]), {
    changed: [],
    problems: ["films: the PeerTube account films was blocked by hand"],
  });
  assert.equal(peertube.named("films").blocked, true);
});

for (const [who, fields] of Object.entries({
  "a stranger with another password": { password: "their-password" },
  "a stranger with the same address": { password: "their-password", email: FILMS.email },
  "a single sign-on account": { pluginAuth: "peertube-plugin-auth-openid-connect" },
  "a single sign-on account that carries the mark": { pluginAuth: "peertube-plugin-auth-openid-connect", marker: MARKER },
})) {
  test(`the account of ${who} is named and left as it was`, async () => {
    peertube.add({ username: "films", channel: FILMS.channel, ...fields });
    const before = structuredClone(peertube.named("films"));
    assert.deepEqual(await peertube.deploy([FILMS]), {
      changed: [],
      problems: ["films: the PeerTube account films belongs to somebody else"],
      });
    assert.deepEqual(peertube.named("films"), before);
    assert.deepEqual(writes(), []);
  });
}

test("an administrator is never turned into an upload account, not even with the pinned password", async () => {
  peertube.add({ username: "films", channel: FILMS.channel, password: PINNED, role: ROLE.administrator });
  assert.deepEqual((await peertube.deploy([FILMS])).problems, ["films: the PeerTube account films holds another role than User"]);
  assert.equal(peertube.named("films").marker, null);
});

test("an account a stopped deploy created but never marked is recognised by the pinned password", async () => {
  peertube.add({ username: "films", channel: FILMS.channel, password: PINNED, quota: FILMS.quota });
  assert.deepEqual(await peertube.deploy([FILMS]), { changed: ["films claimed"], problems: [] });
  assert.deepEqual((await peertube.deploy([])).changed, ["films blocked"]);
});

test("an account the role group hook took between creation and mark is named", async () => {
  peertube.onCreate = (account) => { account.pluginAuth = "peertube-plugin-auth-openid-connect"; };
  assert.deepEqual((await peertube.deploy([FILMS])).problems, ["films: the account was handed to a sign-in plugin"]);
});

test("another channel in the list is refused, because PeerTube cannot rename one", async () => {
  await peertube.deploy([FILMS]);
  const { problems } = await peertube.deploy([{ ...FILMS, channel: "renamed" }]);
  assert.deepEqual(problems, ["films: the PeerTube account films has no channel renamed, and PeerTube cannot rename one"]);
  assert.deepEqual(writes(), []);
});

test("one refused account keeps neither the others from converging nor a left one from being blocked", async () => {
  const left = { ...FILMS, key: "left", username: "left", channel: "left_films" };
  await peertube.deploy([left]);
  peertube.add({ username: "films", password: "their-password" });
  const clips = { ...FILMS, key: "clips", username: "clips", channel: "platform_clips" };
  assert.deepEqual(await peertube.deploy([FILMS, clips]), {
    changed: ["left blocked", "clips created"],
    problems: ["films: the PeerTube account films belongs to somebody else"],
  });
  assert.equal(peertube.named("left").blockedReason, LEFT);
});

test("a refusal of PeerTube is passed on with its reason, never with the password it echoes", async () => {
  const refused = await peertube.deploy([{ ...FILMS, password: "tiny!" }]);
  assert.deepEqual(refused.problems, ["films: PeerTube answered 400: Incorrect request parameters: password"]);
  const taken = await peertube.deploy([{ ...FILMS, channel: peertube.add({ username: "somebody" }).channels[0] }]);
  assert.match(taken.problems[0], /^films: PeerTube answered 409: Channel with name \S+ already exists\.$/);
});

test("nothing that is printed holds a password, whatever happens", async () => {
  const runs = [
    await peertube.deploy([FILMS]),
    await peertube.deploy([{ ...FILMS, password: "rotated-password" }]),
    await peertube.deploy([FILMS], { headers: {} }),
    await peertube.deploy([FILMS], { url: "http://127.0.0.1:1" }),
    await peertube.deploy([FILMS], { database: { host: "elsewhere", password: PINNED } }),
    await peertube.run(PINNED),
  ];
  assert.deepEqual(runs.map(({ problems }) => problems.length), [0, 0, 1, 1, 1, 1]);
  assert.doesNotMatch(JSON.stringify(runs), /pinned-password|rotated-password|root-token/);
});
