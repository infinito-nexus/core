"use strict";

const { join, sep } = require("node:path");

const helpers = require("./helpers");

const NAME = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/**
 * @param {string} directory holding one folder per sync
 * @param {string} id
 * @returns {object} the rules of the sync as they lie in its folder now
 */
function load(directory, id) {
  if (typeof id !== "string" || !NAME.test(id)) {
    throw new helpers.PublicError("The name of a sync holds lower-case letters, digits and single dashes");
  }
  const folder = join(directory, id);
  for (const path of Object.keys(require.cache)) {
    if (path.startsWith(folder + sep)) {
      delete require.cache[path];
    }
  }
  return require(folder)(helpers);
}

module.exports = { NAME, load };
