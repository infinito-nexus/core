"use strict";

const SYNC = require("../flows/sync.json");
const MAIL = require("../flows/mail.json");

const WHOLE = /^\{\{(\w+)\}\}$/;
const PART = /\{\{(\w+)\}\}/g;

function fill(template, values) {
  if (Array.isArray(template)) {
    return template.map((entry) => fill(entry, values));
  }
  if (template && typeof template === "object") {
    return Object.fromEntries(Object.entries(template).map(([key, value]) => [key, fill(value, values)]));
  }
  if (typeof template !== "string") {
    return template;
  }
  const whole = WHOLE.exec(template);
  return whole ? values[whole[1]] : template.replace(PART, (match, name) => values[name]);
}

/**
 * @param {{id: string, interval: number}[]} syncs the active ones
 * @param {object|null} mail the mail server, null when the deployment sends none
 * @returns {object[]} the flows as the repository wants them
 */
function reviewed(syncs, mail) {
  const tabs = syncs.flatMap(({ id, interval }) => fill(SYNC, { id, interval: String(interval) }));
  if (!mail) {
    return tabs;
  }
  const values = {
    sources: syncs.map(({ id }) => `${id}-mail`),
    host: mail.host,
    port: String(mail.port),
    authtype: mail.authenticated ? "BASIC" : "NONE",
    secure: mail.secure,
  };
  return [...tabs, ...fill(MAIL, values)];
}

/**
 * @param {string} id
 * @returns {string} the node that holds the settings of the sync
 */
const settingsNode = (id) => `${id}-run`;

const MAIL_NODE = "mail-send";

module.exports = { MAIL_NODE, reviewed, settingsNode };
