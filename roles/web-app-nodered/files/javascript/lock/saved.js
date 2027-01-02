"use strict";

const { mkdirSync } = require("node:fs");
const { join } = require("node:path");

/**
 * @param {string} data the data directory of Node-RED
 * @param {Date} now
 * @returns {string} the folder for what the lock takes away at this point in time
 */
function savedFolder(data, now) {
  const folder = join(data, "lock", "saved", now.toISOString().replaceAll(":", "-"));
  mkdirSync(folder, { recursive: true, mode: 0o700 });
  return folder;
}

module.exports = { savedFolder };
