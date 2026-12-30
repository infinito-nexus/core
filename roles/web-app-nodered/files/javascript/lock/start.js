"use strict";

const { existsSync, readdirSync, renameSync, rmSync } = require("node:fs");
const { join } = require("node:path");

const { savedFolder } = require("./saved");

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

module.exports = { tidy };
