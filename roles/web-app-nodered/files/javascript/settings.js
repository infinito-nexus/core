"use strict";

const { join } = require("node:path");

const { Pool } = require("pg");

const { Engine } = require("./engine/engine");
const { Store } = require("./engine/store");
const { configuration, forget } = require("./environment");
const { createIdentity } = require("./identity");
const { reviewed, tidy } = require("./lock/start");

const DATA = "/data";
const POOL_SIZE = 10;
const LOGIN_TIMEOUT_MS = 10_000;

const configured = configuration(process.env);
forget(process.env);

const log = (line) => console.log(`[sync] ${line}`);
const left = tidy(DATA, { open: configured.open, now: new Date() });
if (left) {
  log(`the closed lock moved programs of the data folder to ${left}`);
}
const safeMode = !configured.open && !reviewed(DATA);
if (safeMode) {
  log("the closed lock starts no flow before the next deploy, because the flows are not those of the last one");
}

function connections(max) {
  const pool = new Pool({ ...configured.database, max, connectionTimeoutMillis: LOGIN_TIMEOUT_MS });
  const report = (error) => log(`database: ${error.code || error.name}`);
  pool.on("error", report);
  pool.on("connect", (client) => client.on("error", report));
  return pool;
}

const store = new Store({
  pool: connections(POOL_SIZE),
  // A run holds its lock on one connection and asks on others: out of one limited pool, enough runs at once would wait for each other forever.
  locks: connections(Infinity),
  directory: join(__dirname, "sql"),
});
const engine = new Engine({ store, retry: configured.retry, retentionDays: configured.retentionDays, log });
const identity = createIdentity(configured);

module.exports = {
  uiPort: configured.port,
  userDir: DATA,
  flowFile: "flows.json",
  flowFilePretty: true,
  safeMode,
  credentialSecret: configured.credentialSecret,
  httpAdminRoot: "/editor",
  httpNodeRoot: "/",
  disableEditor: !configured.open,
  adminAuth: identity.adminAuth,
  httpNodeAuth: identity.guard,
  nodesDir: [__dirname],
  nodesExcludes: ["90-exec.js", "10-file.js", "23-watch.js"],
  externalModules: {
    autoInstall: false,
    palette: { allowInstall: false, allowUpdate: false, allowUpload: false },
    modules: { allowInstall: false },
  },
  functionExternalModules: false,
  functionTimeout: 0,
  diagnostics: { enabled: false, ui: false },
  telemetry: { enabled: false, locked: true, updateNotification: false },
  editorTheme: { projects: { enabled: false }, tours: false },
  exportGlobalContextKeys: false,
  logging: { console: { level: "info", metrics: false, audit: false } },
  infinito: {
    engine,
    store,
    syncs: join(DATA, "syncs"),
    mail: configured.mail && { from: configured.mail.from, to: configured.mail.to },
    editor: configured.open ? "/editor/" : null,
    held: safeMode,
  },
};
