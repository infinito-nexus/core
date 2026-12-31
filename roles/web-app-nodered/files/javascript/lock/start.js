"use strict";

const { existsSync, readFileSync, readdirSync, renameSync, rmSync } = require("node:fs");
const { join } = require("node:path");

const { CREDENTIALS, digestOf, memory } = require("./deploy");
const { equal } = require("./merge");
const { savedFolder } = require("./saved");

const FLOWS = "flows.json";
const SESSIONS = ".sessions.json";
const LOADED_AT_START = ["nodes", "node_modules"];

/**
 * @param {string} data the data directory of Node-RED
 * @param {object} options
 * @param {boolean} options.open whether flows may be changed
 * @param {Date} options.now
 * @returns {string|null} the folder that holds the programs a person left, null when there was none or the lock is open
 */
function tidy(data, { open, now }) {
  // Node-RED keeps the rights of a session as they were at the sign-in, so an old one would still write with the lock closed.
  rmSync(join(data, SESSIONS), { force: true });
  const left = LOADED_AT_START.filter((name) => existsSync(join(data, name)) && readdirSync(join(data, name)).length);
  if (open || !left.length) {
    return null;
  }
  const folder = savedFolder(data, now);
  left.forEach((name) => renameSync(join(data, name), join(folder, name)));
  return folder;
}

/**
 * @param {string} path of the flows Node-RED would start
 * @param {object[][]} known
 * @returns {boolean} whether they equal one of the known ones; a file nobody can read as flows equals none
 */
function holdsOne(path, known) {
  try {
    const current = existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : [];
    return known.some((flows) => equal(flows, current));
  } catch {
    return false;
  }
}

/**
 * @param {string} data the data directory of Node-RED
 * @returns {boolean} whether it holds the credentials of the last finished deploy and its flows, or those of a deploy that broke off since
 */
function reviewed(data) {
  const { flows, coming, credentials } = memory(data).read();
  return holdsOne(join(data, FLOWS), [flows, coming].filter(Boolean)) && digestOf(join(data, CREDENTIALS)) === credentials;
}

module.exports = { reviewed, tidy };
