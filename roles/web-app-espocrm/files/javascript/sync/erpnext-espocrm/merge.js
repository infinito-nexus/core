"use strict";

const { createHmac } = require("node:crypto");

const FIELDS = {
  company: ["name", "street", "town", "state", "postcode", "country", "phone", "mail"],
  contact: ["firstName", "lastName", "phone", "mail"],
};

/** @returns {(name: string, value: string) => string} a mark that tells whether a value moved and not what it is */
const marker = (key) => (name, value) => createHmac("sha256", key).update(JSON.stringify([name, value])).digest("base64url").slice(0, 16);

/**
 * Decides for every field which side gets the value of the other one. A side that moved since the last run wins; when
 * both moved, the entry saved last wins. Two entries that meet for the first time fill each other's empty fields.
 *
 * @param {string[]} fields
 * @param {{values: Record<string, string>, changed: number, times?: Record<string, number>}} left `times` dates the fields
 *   the application keeps in another entry than the rest
 * @param {{values: Record<string, string>, changed: number, times?: Record<string, number>}} right
 * @param {Record<string, string>} known the marks of the last run
 * @param {(name: string, value: string) => string} mark
 * @returns {{left: Record<string, string>, right: Record<string, string>}} what has to be written on each side
 */
function merge(fields, left, right, known, mark) {
  const writes = { left: {}, right: {} };
  fields.forEach((name) => {
    const [here, there] = [left.values[name], right.values[name]];
    if (here === there) {
      return;
    }
    const moved = (value) => (known[name] ? mark(name, value) !== known[name] : value !== "");
    const [before, after] = [left, right].map(({ changed, times }) => (times && name in times ? times[name] : changed));
    const leftWins = moved(here) === moved(there) ? before >= after : moved(here);
    Object.assign(leftWins ? writes.right : writes.left, { [name]: leftWins ? here : there });
  });
  return writes;
}

module.exports = { FIELDS, marker, merge };
