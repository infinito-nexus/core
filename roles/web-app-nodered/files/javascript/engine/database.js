"use strict";

const { PublicError } = require("./http");

const LOGIN_TIMEOUT_MS = 10_000;

const failsWithTheNextQuery = () => {};

/**
 * @param {{host: string, port: number, database: string, user: string, password: string}} access
 * @param {typeof import("pg").Client} [Client]
 * @returns {Promise<import("pg").Client>} one connection, which the rules close in `release`
 */
async function connect({ host, port, database, user, password }, Client = require("pg").Client) {
  const client = new Client({ host, port, database, user, password, connectionTimeoutMillis: LOGIN_TIMEOUT_MS });
  client.on("error", failsWithTheNextQuery);
  try {
    await client.connect();
  } catch (error) {
    throw Object.assign(new PublicError(`The database ${database} on ${host} cannot be used (${error.code || error.name})`), { transient: true });
  }
  return client;
}

module.exports = { connect };
