"use strict";

const { createHash } = require("node:crypto");
const { copyFileSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { isDeepStrictEqual } = require("node:util");

const { describe } = require("../engine/engine");
const { PublicError } = require("../engine/http");
const { load } = require("../engine/loader");
const { MAIL_NODE, reviewed, settingsNode } = require("./flows");
const { equal, merge } = require("./merge");
const { savedFolder } = require("./saved");
const { seal, unseal } = require("./seal");
const { syncFiles } = require("./syncs");

const PRIVATE = { mode: 0o600 };
const CREDENTIALS = "flows_cred.json";
const CREDENTIALS_NAME = "the settings and passwords of the nodes";
const NOTHING = { flows: [], coming: null, syncs: {}, files: {}, sealed: null, credentials: null };

const digest = (content) => createHash("sha256").update(content).digest("hex");
const digestOf = (path) => (existsSync(path) ? digest(readFileSync(path)) : null);

/**
 * @param {string} data the data directory of Node-RED
 * @param {string} secret
 */
function memory(data, secret) {
  const path = join(data, "lock", "base.json");

  function read() {
    return existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : NOTHING;
  }

  function write({ given, ...rest }) {
    writeFileSync(`${path}.next`, JSON.stringify(given ? { ...rest, sealed: seal(secret, given) } : rest), PRIVATE);
    renameSync(`${path}.next`, path);
  }

  /** @returns {Record<string, object>} what the deploys gave each node; nothing after the secret was changed, so that all of it counts as new */
  function given({ sealed }) {
    try {
      return sealed ? unseal(secret, sealed) : {};
    } catch {
      return {};
    }
  }

  return { given, read, write };
}

/**
 * @param {string} data the data directory of Node-RED
 * @param {object[]} flows the flows Node-RED runs
 * @param {Date} now
 * @returns {string} the folder that holds them and their encrypted credentials now
 */
function keep(data, flows, now) {
  const folder = savedFolder(data, now);
  writeFileSync(join(folder, "flows.json"), JSON.stringify(flows, null, 2), PRIVATE);
  if (existsSync(join(data, CREDENTIALS))) {
    copyFileSync(join(data, CREDENTIALS), join(folder, CREDENTIALS));
  }
  return folder;
}

/**
 * @param {string} directory where the files of the sync lie meanwhile
 * @param {{id: string, files: Record<string, string>, settings: object}} install
 * @throws {PublicError} when its rules refuse the settings. `final` is false when the same settings can pass later,
 *   for example because an application does not answer yet
 */
async function verify(directory, { id, files, settings }) {
  const staged = syncFiles(directory);
  staged.install(id, files);
  try {
    const rules = load(directory, id);
    rules.check(settings);
    await rules.verify?.(settings);
  } catch (error) {
    throw Object.assign(new PublicError(`${id}: ${describe(error)}`), { final: !error.transient });
  } finally {
    staged.remove(id);
  }
}

/**
 * @param {object} order
 * @param {string[]} order.expected the syncs whose applications are deployed and whose setting is on
 * @param {{id: string, files: Record<string, string>, settings: object}|null} order.install a sync its role hands over now
 * @param {object} surroundings
 * @param {import("./admin").Admin} surroundings.admin
 * @param {string} surroundings.data the data directory of Node-RED
 * @param {string} surroundings.secret encrypts the credentials of the flows, here and in Node-RED
 * @param {boolean} surroundings.open whether a changed flow stays
 * @param {object|null} surroundings.mail
 * @param {() => Promise<any>} surroundings.takeOver keeps what an older program knew, before the sync can run
 * @param {() => Date} [surroundings.now]
 * @returns {Promise<{changed: boolean, active: string[], restored: string[], differing: string[], saved: string|null}>}
 */
async function deploy({ expected, install }, { admin, data, secret, open, mail, takeOver, now = () => new Date() }) {
  mkdirSync(join(data, "lock"), { recursive: true, mode: 0o700 });
  const files = syncFiles(join(data, "syncs"));
  const remembered = memory(data, secret);
  const last = remembered.read();
  const given = remembered.given(last);
  const fresh = {};
  const digests = { ...last.files };
  let renewed = false;

  if (install && expected.includes(install.id)) {
    await verify(join(data, "lock", "verify"), install);
    await takeOver();
    fresh[settingsNode(install.id)] = { config: JSON.stringify(install.settings) };
    digests[install.id] = digest(JSON.stringify(install.files));
    renewed = digests[install.id] !== last.files[install.id] || !files.holds(install.id, install.files);
    files.install(install.id, install.files);
  }
  if (mail?.authenticated) {
    fresh[MAIL_NODE] = { userid: mail.username, password: mail.password };
  }
  files.installed().filter((id) => !expected.includes(id)).forEach(files.remove);
  const active = files.installed().filter((id) => id === install?.id || last.syncs[id]);
  const syncs = Object.fromEntries(active.map((id) => [id, id === install?.id ? { interval: install.settings.interval_seconds } : last.syncs[id]]));
  const gone = Object.keys(last.syncs).some((id) => !active.includes(id));

  const wanted = reviewed(active.map((id) => ({ id, interval: syncs[id].interval })), mail);
  const known = [...active.map(settingsNode), MAIL_NODE].filter((node) => fresh[node] ?? (node !== MAIL_NODE && given[node]));
  const credentials = Object.fromEntries(known.map((node) => [node, fresh[node] ?? given[node]]));
  const changed = Object.fromEntries(Object.entries(fresh).filter(([node, value]) => !isDeepStrictEqual(given[node], value)));
  const tampered = last.credentials !== digestOf(join(data, CREDENTIALS));

  const { flows: current, rev } = await admin.read();
  const { flows, lost, differing } = merge({ reviewed: wanted, base: last.flows, coming: last.coming, current, open });
  const names = tampered ? [CREDENTIALS_NAME] : [];
  const restored = open ? lost : [...lost, ...names];
  const saved = restored.length ? keep(data, current, now()) : null;

  const push = renewed || gone || Object.keys(changed).length > 0 || (tampered && !open) || !equal(flows, current);
  if (push) {
    const sent = open ? changed : credentials;
    remembered.write({ ...last, coming: wanted });
    await admin.write(
      flows.map((node) => (sent[node.id] ? { ...node, credentials: sent[node.id] } : node)),
      rev,
    );
  }
  remembered.write({
    flows: wanted,
    coming: null,
    syncs,
    files: Object.fromEntries(active.map((id) => [id, digests[id]])),
    given: credentials,
    credentials: tampered && open ? last.credentials : digestOf(join(data, CREDENTIALS)),
  });
  return { changed: push, active, restored, differing: open ? [...differing, ...names] : differing, saved };
}

module.exports = { CREDENTIALS, deploy, digestOf, memory };
