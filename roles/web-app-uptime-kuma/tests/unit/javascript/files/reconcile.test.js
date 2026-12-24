const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const { reconcile, MARKER } = require(
  path.resolve(__dirname, "../../../../../../roles/web-app-uptime-kuma/files/javascript/reconcile.js"),
);

const ACCOUNT = { username: "administrator", password: "current" };
const MAIL = { type: "smtp", smtpHost: "mail.example.test" };
const PAGE = { slug: "default", group: "Apps", hidden: [], config: { title: "Uptime Kuma" } };
const FRESH = { gated: true, account: null, secondFactor: false };
const monitor = (key) => ({ key, name: key, url: `https://${key}.example.test/`, interval: 60 });
const wishes = (changes) => ({
  account: ACCOUNT,
  settings: { checkUpdate: false, disableAuth: true },
  notification: MAIL,
  monitors: [monitor("git"), monitor("wiki")],
  status_page: PAGE,
  ...changes,
});
const clone = (value) => structuredClone(value);

/**
 * An Uptime Kuma that keeps its state in memory and answers like the
 * connection of the script: with the same names, the same defaults and the
 * same refusals. `writes` lists the events that changed something.
 * @param {object} start
 * @param {boolean} start.gated whether the proxy signs people in.
 * @param {object|null} start.account the stored account, null before the first start.
 * @param {boolean} start.secondFactor whether the account asks for a second factor.
 */
function uptimeKuma({ gated, account, secondFactor }) {
  const state = { account, settings: { serverTimezone: "UTC" }, monitors: [], notifications: [], pages: [], writes: [] };
  let next = 1;
  const page = (slug) => state.pages.find((entry) => entry.slug === slug);
  const events = {
    setup: (username, password) => (state.account = { username, password }),
    getSettings: () => ({ data: clone(state.settings) }),
    setSettings: (settings, password) => {
      assert.equal(password, state.account.password);
      state.settings = settings;
    },
    addNotification: (fields, id) => {
      const entry = { id: id ?? next++, name: fields.name, config: JSON.stringify(fields) };
      state.notifications = [...state.notifications.filter((other) => other.id !== id), entry];
      return { id: entry.id };
    },
    deleteNotification: (id) => {
      state.notifications = state.notifications.filter((entry) => entry.id !== id);
      for (const entry of state.monitors) delete entry.notificationIDList[id];
    },
    add: (fields) => {
      state.monitors.push({ ...clone(fields), id: next });
      return { monitorID: next++ };
    },
    editMonitor: (fields) => {
      const known = new Set(state.notifications.map((entry) => String(entry.id)));
      assert.ok(Object.keys(fields.notificationIDList).every((id) => known.has(id)), "names a deleted notification");
      state.monitors = state.monitors.map((entry) => (entry.id === fields.id ? clone(fields) : entry));
    },
    deleteMonitor: (id) => {
      state.monitors = state.monitors.filter((entry) => entry.id !== id);
      for (const { groups } of state.pages) {
        for (const group of groups) group.monitorList = group.monitorList.filter((entry) => entry.id !== id);
      }
    },
    addStatusPage: (title, slug) => state.pages.push({ slug, config: { title, icon: "/icon.svg" }, groups: [] }),
    getStatusPage: (slug) => ({ config: clone(page(slug).config) }),
    saveStatusPage: (slug, config, icon, groups) => Object.assign(page(slug), { config: { ...config, icon }, groups }),
  };
  return {
    state,
    gated,
    needsSetup: async () => state.account === null,
    login: async ({ username, password }) => {
      if (state.account.username !== username || state.account.password !== password) {
        return { ok: false, msg: "authIncorrectCreds" };
      }
      return secondFactor ? { tokenRequired: true } : { ok: true };
    },
    disconnectOthers: () => state.writes.push("disconnectOthers"),
    resetAccount: async (wanted) => {
      state.writes.push("resetAccount");
      state.account = clone(wanted);
    },
    call: async (event, ...values) => {
      if (!event.startsWith("get")) state.writes.push(event);
      return { ok: true, ...events[event](...values) };
    },
    monitors: () => clone(state.monitors),
    notifications: () => clone(state.notifications),
    statusPages: () => clone(state.pages),
    publicGroups: async (slug) => clone(page(slug).groups),
  };
}

async function deployed(changes) {
  const app = uptimeKuma(FRESH);
  await reconcile(app, wishes(changes));
  app.state.writes = [];
  return app;
}

test("the first deploy watches every app and a second one writes nothing", async () => {
  const app = uptimeKuma(FRESH);
  const first = await reconcile(app, wishes({}));
  assert.deepEqual(first, {
    changed: true,
    added: ["git", "wiki"],
    edited: [],
    removed: [],
    updated: ["account", "settings", "mail alert", "status page"],
  });
  assert.deepEqual(app.state.monitors.map(({ name }) => name), ["git", "wiki"]);
  assert.deepEqual(app.state.account, ACCOUNT);
  app.state.writes = [];

  const second = await reconcile(app, wishes({}));
  assert.deepEqual(second, { changed: false, added: [], edited: [], removed: [], updated: [] });
  assert.deepEqual(app.state.writes, []);
});

test("an app that is gone loses its monitor and a new one gets one", async () => {
  const app = await deployed({});
  const result = await reconcile(app, wishes({ monitors: [monitor("git"), monitor("chat")] }));
  assert.deepEqual(result, {
    changed: true,
    added: ["chat"],
    edited: [],
    removed: ["wiki"],
    updated: ["status page"],
  });
  assert.deepEqual(app.state.monitors.map(({ name }) => name), ["git", "chat"]);
});

test("monitors made by hand stay as they are", async () => {
  const app = await deployed({});
  const own = [
    { id: 90, name: "router", url: "https://router.example.test/", description: null, notificationIDList: {} },
    { id: 91, name: "printer", url: "https://printer.example.test/", description: "second floor", notificationIDList: {} },
  ];
  app.state.monitors.push(...clone(own));
  const result = await reconcile(app, wishes({}));
  assert.equal(result.changed, false);
  assert.deepEqual(app.state.monitors.filter(({ id }) => id >= 90), own);
});

test("a monitor that asks another way or turns the answer round is repaired", async () => {
  const app = await deployed({});
  Object.assign(app.state.monitors[0], { type: "ping" });
  Object.assign(app.state.monitors[1], { upsideDown: true });
  const result = await reconcile(app, wishes({}));
  assert.deepEqual(result.edited, ["git", "wiki"]);
  assert.deepEqual(app.state.monitors.map(({ type, upsideDown }) => [type, upsideDown]), [
    ["http", false],
    ["http", false],
  ]);
});

test("a changed monitor is repaired and keeps what the operator added to it", async () => {
  const app = await deployed({});
  app.state.notifications.push({ id: 80, name: "chat alert", config: "{}" });
  Object.assign(app.state.monitors[0], { url: "https://elsewhere.example.test/", weight: 7 });
  app.state.monitors[0].notificationIDList[80] = true;
  const result = await reconcile(app, wishes({}));
  assert.deepEqual(result.edited, ["git"]);
  assert.equal(app.state.monitors[0].url, "https://git.example.test/");
  assert.equal(app.state.monitors[0].weight, 7);
  assert.equal(app.state.monitors[0].notificationIDList[80], true);
});

test("a copy of a managed monitor becomes the operator's own", async () => {
  const app = await deployed({});
  app.state.monitors.push({ ...clone(app.state.monitors[0]), id: 70, name: "git copy" });
  await reconcile(app, wishes({}));
  assert.equal(app.state.monitors.find(({ id }) => id === 70).description, "");
  app.state.writes = [];
  await reconcile(app, wishes({ monitors: [monitor("wiki")] }));
  assert.deepEqual(app.state.monitors.map(({ name }) => name), ["wiki", "git copy"]);
});

test("a deploy that names no app removes nothing", async () => {
  const app = await deployed({});
  await assert.rejects(reconcile(app, wishes({ monitors: [] })), /names no app/);
  assert.equal(app.state.monitors.length, 2);
});

test("the mail notification goes when mail goes, and the monitors survive it", async () => {
  const app = await deployed({});
  assert.equal(app.state.notifications.length, 1);
  const result = await reconcile(app, wishes({ notification: null, monitors: [{ ...monitor("git"), interval: 90 }] }));
  assert.equal(result.changed, true);
  assert.deepEqual(app.state.notifications, []);
  assert.deepEqual(app.state.monitors[0].notificationIDList, {});
  assert.equal((await reconcile(app, wishes({ notification: null, monitors: [{ ...monitor("git"), interval: 90 }] }))).changed, false);
});

test("the status page lists every app without its address and keeps the operator's groups", async () => {
  const app = await deployed({});
  const [page] = app.state.pages;
  assert.deepEqual(page.groups, [
    { name: "Apps", monitorList: [{ id: 2, sendUrl: false }, { id: 3, sendUrl: false }] },
  ]);
  page.config.footerText = "Call us";
  page.groups = [
    { name: "Own", monitorList: [{ id: 2, sendUrl: true }, { id: 60, sendUrl: true }] },
    { name: "Apps", monitorList: [{ id: 3, sendUrl: false }] },
  ];
  const result = await reconcile(app, wishes({}));
  assert.equal(result.changed, true);
  assert.deepEqual(page.groups, [
    { name: "Own", monitorList: [{ id: 2, sendUrl: false }, { id: 60, sendUrl: true }] },
    { name: "Apps", monitorList: [{ id: 3, sendUrl: false }] },
  ]);
  assert.equal(page.config.footerText, "Call us");
});

test("a hidden app leaves the status page, stays watched and comes back when it is no longer hidden", async () => {
  const app = await deployed({});
  const hidden = wishes({ status_page: { ...PAGE, hidden: ["wiki"] } });
  assert.deepEqual((await reconcile(app, hidden)).updated, ["status page"]);
  assert.deepEqual(app.state.pages[0].groups, [{ name: "Apps", monitorList: [{ id: 2, sendUrl: false }] }]);
  assert.equal(app.state.monitors.length, 2);
  assert.equal((await reconcile(app, hidden)).changed, false);
  await reconcile(app, wishes({}));
  assert.deepEqual(app.state.pages[0].groups[0].monitorList.map(({ id }) => id), [2, 3]);
});

test("a new title or logo reaches the status page once", async () => {
  const app = await deployed({});
  const branded = wishes({ status_page: { ...PAGE, config: { title: "Status", icon: "/logo.svg" } } });
  assert.equal((await reconcile(app, branded)).changed, true);
  assert.deepEqual(app.state.pages[0].config, { title: "Status", icon: "/logo.svg" });
  assert.equal((await reconcile(app, branded)).changed, false);
});

test("a deploy without a status page creates none", async () => {
  const app = await deployed({ status_page: null });
  assert.deepEqual(app.state.pages, []);
});

test("a rotated password reaches the account", async () => {
  const app = uptimeKuma({ ...FRESH, account: { username: "administrator", password: "old" } });
  assert.equal((await reconcile(app, wishes({}))).changed, true);
  assert.deepEqual(app.state.writes.slice(0, 2), ["resetAccount", "disconnectOthers"]);
  assert.deepEqual(app.state.account, ACCOUNT);
});

test("a second factor stops the deploy only where the app itself signs people in", async () => {
  await assert.rejects(reconcile(uptimeKuma({ account: ACCOUNT, secondFactor: true, gated: false }), wishes({})), /second factor/);
  const gated = await reconcile(uptimeKuma({ gated: true, account: ACCOUNT, secondFactor: true }), wishes({}));
  assert.deepEqual(gated.added, ["git", "wiki"]);
});

test("the marker names the app, so a renamed monitor is still found", async () => {
  const app = await deployed({});
  app.state.monitors[0].name = "renamed by hand";
  const result = await reconcile(app, wishes({}));
  assert.deepEqual(result.edited, ["git"]);
  assert.deepEqual(app.state.monitors.map(({ name, description }) => [name, description]), [
    ["git", `${MARKER}git`],
    ["wiki", `${MARKER}wiki`],
  ]);
});
