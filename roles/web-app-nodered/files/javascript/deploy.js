"use strict";

const { readFileSync } = require("node:fs");
const { join } = require("node:path");

const { request } = require("./engine/http");
const { Store } = require("./engine/store");
const { configuration } = require("./environment");
const { Admin } = require("./lock/admin");
const { deploy } = require("./lock/deploy");

const DATA = "/data";
const STANDARD_INPUT = 0;
const LOGIN_TIMEOUT_MS = 10_000;
const FAILED = 1;
const REFUSED = 2;

async function withStore(database, work) {
  const { Pool } = require("pg");
  const pool = new Pool({ ...database, max: 1, connectionTimeoutMillis: LOGIN_TIMEOUT_MS });
  try {
    return await work(new Store({ pool, directory: join(__dirname, "sql") }));
  } finally {
    await pool.end();
  }
}

/**
 * @param {Record<string, string|undefined>} env
 * @param {string} input the order as JSON; `install.memory` holds what an older program knew about the sync
 * @param {object} [surroundings]
 * @param {(database: object, work: (store: import("./engine/store").Store) => Promise<T>) => Promise<T>} [surroundings.connect]
 * @param {string} [surroundings.data] the data directory of Node-RED
 * @template T
 */
async function main(env, input, { connect = withStore, data = DATA } = {}) {
  const { port, secret, credentialSecret, open, mail, database } = configuration(env);
  const order = JSON.parse(input);
  const { id, memory } = order.install ?? {};
  const takeOver = async () => memory && connect(database, (store) => store.takeOver(id, memory));
  const admin = new Admin({ url: `http://127.0.0.1:${port}/editor`, secret, request });
  return deploy(order, { admin, data, secret: credentialSecret, open, mail, takeOver });
}

module.exports = { main };

if (require.main === module) {
  main(process.env, readFileSync(STANDARD_INPUT, "utf8")).then(
    (result) => process.stdout.write(`${JSON.stringify(result)}\n`),
    (error) => {
      process.stderr.write(`${error.message}\n`);
      process.exitCode = error.final ? REFUSED : FAILED;
    },
  );
}
