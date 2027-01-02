/**
 * Brings the account, the settings, the mail notification, the managed
 * monitors and the status page of a running Uptime Kuma in line with the
 * deploy. It runs in the app's container, reads its wishes as JSON from
 * stdin and prints one line, RESULT_PREFIX followed by the JSON result, among
 * the log lines of the app's own modules.
 *
 * Stdin:
 *   url, timeout_ms: address of the app and the limit for one answer.
 *   account: username and password of the app's only account.
 *   settings: general settings to pin.
 *   notification: fields of the mail notification, null for none.
 *   monitors: list of {key, name, url, ...}, one per deployed app.
 *   status_page: {slug, group, hidden, config}, null when nobody could open one;
 *     hidden lists the keys of the monitors the page never shows, config holds
 *     the pinned fields of the page, title and icon included.
 */

const { readFileSync } = require("node:fs");
const { createRequire } = require("node:module");

const appRequire = createRequire("/app/");

const RESULT_PREFIX = "UPTIME_KUMA_RESULT=";
const MARKER = "Managed by the deploy: ";
const NOTIFICATION = `${MARKER}mail`;
const PINNED = { type: "http", method: "GET", upsideDown: false };
const NEW_MONITOR = {
  parent: null,
  domainExpiryNotification: false,
  conditions: [],
  kafkaProducerBrokers: [],
  kafkaProducerSaslOptions: { mechanism: "None" },
  rabbitmqNodes: [],
};

const isEqual = (left, right) => JSON.stringify(left) === JSON.stringify(right);
const differs = (current, wanted) => Object.keys(wanted).some((key) => !isEqual(current[key], wanted[key]));
const managedKey = (monitor) =>
  monitor.description?.startsWith(MARKER) ? monitor.description.slice(MARKER.length) : null;

async function reconcileAccount(app, account) {
  let changed = false;
  if (await app.needsSetup()) {
    await app.call("setup", account.username, account.password);
    changed = true;
  }
  let answer = await app.login(account);
  if (answer.msg === "authIncorrectCreds") {
    await app.resetAccount(account);
    changed = true;
    answer = await app.login(account);
    app.disconnectOthers();
  }
  if (!answer.ok && !(answer.tokenRequired && app.gated)) {
    throw new Error(
      answer.tokenRequired
        ? "The app's account asks for a second factor. Switch it off in the app's security settings and deploy again"
        : answer.msg,
    );
  }
  return changed;
}

async function reconcileSettings(app, wanted, password) {
  const { data } = await app.call("getSettings");
  if (!differs(data, wanted)) return false;
  await app.call("setSettings", { nscd: true, ...data, ...wanted }, password);
  return true;
}

const managedNotification = (app) => app.notifications().find(({ name }) => name === NOTIFICATION);

async function saveNotification(app, wanted) {
  const current = managedNotification(app);
  const fields = { ...wanted, name: NOTIFICATION };
  if (current && !differs(JSON.parse(current.config), fields)) return { id: current.id, changed: false };
  const { id } = await app.call("addNotification", fields, current ? current.id : null);
  return { id, changed: true };
}

async function removeNotification(app) {
  const current = managedNotification(app);
  if (current) await app.call("deleteNotification", current.id);
  return Boolean(current);
}

async function reconcileMonitors(app, wanted, notificationID) {
  if (wanted.length === 0) throw new Error("The deploy names no app to watch");
  const result = { monitors: [], added: [], edited: [], removed: [] };
  const managed = new Map();
  for (const monitor of app.monitors()) {
    const key = managedKey(monitor);
    if (key === null) continue;
    if (managed.has(key)) {
      await app.call("editMonitor", { ...monitor, description: "" });
      result.edited.push(monitor.name);
    } else {
      managed.set(key, monitor);
    }
  }
  for (const { key, ...fields } of wanted) {
    const current = managed.get(key);
    managed.delete(key);
    const notificationIDList = { ...current?.notificationIDList };
    if (notificationID !== null) notificationIDList[notificationID] = true;
    const monitor = { ...PINNED, ...fields, description: MARKER + key, notificationIDList };
    if (!current) {
      const { monitorID } = await app.call("add", { ...NEW_MONITOR, ...monitor });
      result.monitors.push({ key, id: monitorID });
      result.added.push(key);
      continue;
    }
    result.monitors.push({ key, id: current.id });
    if (differs(current, monitor)) {
      await app.call("editMonitor", { ...current, ...monitor });
      result.edited.push(key);
    }
  }
  for (const [key, monitor] of managed) {
    await app.call("deleteMonitor", monitor.id);
    result.removed.push(key);
  }
  return result;
}

function publicGroups(groups, { group: name, hidden }, monitors) {
  const isHidden = new Map(monitors.map(({ key, id }) => [id, hidden.includes(key)]));
  const kept = groups.map((group) => ({
    ...group,
    monitorList: group.monitorList
      .filter(({ id }) => !isHidden.get(id))
      .map((monitor) => (isHidden.has(monitor.id) ? { id: monitor.id, sendUrl: false } : monitor)),
  }));
  const listed = new Set(kept.flatMap((group) => group.monitorList.map(({ id }) => id)));
  const missing = [...isHidden.keys()]
    .filter((id) => !isHidden.get(id) && !listed.has(id))
    .map((id) => ({ id, sendUrl: false }));
  if (missing.length === 0) return kept;
  if (!kept.some((group) => group.name === name)) return [{ name, monitorList: missing }, ...kept];
  return kept.map((group) =>
    group.name === name ? { ...group, monitorList: [...group.monitorList, ...missing] } : group,
  );
}

async function reconcileStatusPage(app, wanted, monitors) {
  if (!wanted) return false;
  const { slug } = wanted;
  const exists = app.statusPages().some((page) => page.slug === slug);
  if (!exists) await app.call("addStatusPage", wanted.config.title, slug);
  const { config: stored } = await app.call("getStatusPage", slug);
  const config = { ...stored, ...wanted.config };
  const outline = (groups) =>
    groups.map(({ name, monitorList }) => [name, monitorList.map(({ id, sendUrl }) => [id, Boolean(sendUrl)])]);
  const current = await app.publicGroups(slug);
  const groups = publicGroups(current, wanted, monitors);
  if (!differs(stored, wanted.config) && isEqual(outline(current), outline(groups))) return !exists;
  await app.call("saveStatusPage", slug, config, config.icon, groups);
  return true;
}

async function reconcile(app, wishes) {
  const account = await reconcileAccount(app, wishes.account);
  const settings = await reconcileSettings(app, wishes.settings, wishes.account.password);
  const notification = wishes.notification
    ? await saveNotification(app, wishes.notification)
    : { id: null, changed: false };
  const { monitors, ...apps } = await reconcileMonitors(app, wishes.monitors, notification.id);
  const page = await reconcileStatusPage(app, wishes.status_page, monitors);
  const removedNotification = !wishes.notification && (await removeNotification(app));
  const parts = { account, settings, "mail alert": notification.changed || removedNotification, "status page": page };
  const report = { ...apps, updated: Object.keys(parts).filter((part) => parts[part]) };
  return { changed: Object.values(report).some((names) => names.length > 0), ...report };
}

async function resetAccount({ username, password }) {
  const Database = appRequire("./server/database");
  const { R } = appRequire("redbean-node");
  const User = appRequire("./server/model/user");
  Database.initDataDir({});
  await Database.connect(false, false, true);
  try {
    const user = await R.findOne("user");
    user.username = username;
    await R.store(user);
    await User.resetPassword(user.id, password);
  } finally {
    await Database.close();
  }
}

async function connect({ url, timeout_ms }) {
  const { io } = appRequire("socket.io-client");
  const { UPTIME_KUMA_GATE_HEADER: header, UPTIME_KUMA_GATE_SECRET: secret, UPTIME_KUMA_GATED: gated } = process.env;
  const headers = { [header]: secret };
  const socket = io(url, { reconnection: false, timeout: timeout_ms, extraHeaders: headers });
  const lists = {};
  for (const event of ["monitorList", "notificationList", "statusPageList"]) {
    socket.on(event, (list) => {
      lists[event] = Object.values(list);
    });
  }
  await new Promise((resolve, reject) => {
    setTimeout(() => reject(new Error("The app did not answer in time")), timeout_ms).unref();
    socket.once("connect_error", reject);
    for (const event of ["setup", "autoLogin", "loginRequired"]) socket.once(event, resolve);
  });
  const ask = (event, ...values) => socket.timeout(timeout_ms).emitWithAck(event, ...values);
  return {
    gated: gated === "true",
    close: () => socket.close(),
    needsSetup: () => ask("needSetup"),
    login: ({ username, password }) => ask("login", { username, password, token: "" }),
    resetAccount,
    disconnectOthers: () => socket.emit("disconnectOtherSocketClients"),
    async call(event, ...values) {
      const answer = await ask(event, ...values);
      if (!answer.ok) throw new Error(`${event}: ${answer.msg}`);
      return answer;
    },
    monitors: () => lists.monitorList.sort((left, right) => left.id - right.id),
    notifications: () => lists.notificationList,
    statusPages: () => lists.statusPageList,
    async publicGroups(slug) {
      const signal = AbortSignal.timeout(timeout_ms);
      const response = await fetch(`${url}/api/status-page/${slug}`, { headers, signal });
      if (!response.ok) throw new Error(`The status page answers ${response.status}`);
      return (await response.json()).publicGroupList;
    },
  };
}

async function main() {
  let app;
  let result;
  try {
    const wishes = JSON.parse(readFileSync(0, "utf8"));
    app = await connect(wishes);
    result = { ok: true, ...(await reconcile(app, wishes)) };
  } catch (error) {
    result = { ok: false, reason: error.message };
  }
  app?.close();
  process.stdout.write(`${RESULT_PREFIX}${JSON.stringify(result)}\n`, () => process.exit(result.ok ? 0 : 1));
}

if (require.main === module) main();

module.exports = { reconcile, MARKER, NOTIFICATION, RESULT_PREFIX };
