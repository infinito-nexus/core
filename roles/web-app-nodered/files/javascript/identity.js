"use strict";

const { createHash, createHmac, timingSafeEqual } = require("node:crypto");

const HEADER = "X-Remote-User";
const DEPLOY = "deploy";
const ROLES = ["administrator", "editor", "viewer"];
const PERMISSIONS = {
  administrator: ["*"],
  editor: ["read", "flows.write", "inject.write", "debug.write", "context.write", "settings.write"],
  viewer: ["read"],
};
const OPEN_PATHS = [/^\/hooks\/[a-z0-9-]+\/?$/, /^\/health$/];
const PAGE_WITHOUT_DATA = /^\/(runs\.js|page\.css)?$/;

const digest = (text) => createHash("sha256").update(String(text)).digest();
const same = (left, right) => timingSafeEqual(digest(left), digest(right));
const deployKey = (secret) => createHmac("sha256", secret).update(DEPLOY).digest("hex");

/**
 * @param {object} options
 * @param {string} options.secret what the platform proxy sends in front of an identity
 * @param {Record<string, string>} options.groups role of this application to the full path of its group
 * @param {boolean} options.open whether flows may be changed
 * @param {{username: string, password: string}|null} options.local the one local account, null behind the proxy sign-in
 */
function createIdentity({ secret, groups, open, local }) {
  if (!secret) {
    throw new Error("The secret of the platform proxy is empty");
  }

  function person(username, role) {
    return { username, role, permissions: open ? PERMISSIONS[role] : PERMISSIONS.viewer };
  }

  function fromHeader(value) {
    if (same(value ?? "", deployKey(secret))) {
      return { username: DEPLOY, role: DEPLOY, permissions: PERMISSIONS.administrator };
    }
    const [sent, held, ...name] = String(value ?? "").split("|");
    if (local || held === undefined || !same(sent, secret)) {
      return null;
    }
    const username = name.join("|");
    const paths = held.split(",").map((path) => path.trim());
    const role = ROLES.find((candidate) => groups[candidate] && paths.includes(groups[candidate]));
    return username && role ? person(username, role) : null;
  }

  function fromPassword(username, password) {
    if (!local || !same(username, local.username) || !same(password, local.password)) {
      return null;
    }
    return person(local.username, "administrator");
  }

  function fromRequest(request) {
    if (!local) {
      return fromHeader(request.headers[HEADER.toLowerCase()]);
    }
    const [scheme, encoded] = String(request.headers.authorization || "").split(" ");
    if (scheme !== "Basic" || !encoded) {
      return null;
    }
    const [username, ...password] = Buffer.from(encoded, "base64").toString("utf8").split(":");
    return fromPassword(username, password.join(":"));
  }

  function guard(request, response, next) {
    const open = local ? [...OPEN_PATHS, PAGE_WITHOUT_DATA] : OPEN_PATHS;
    if (open.some((path) => path.test(request.path))) {
      return next();
    }
    request.person = fromRequest(request);
    if (request.person) {
      return next();
    }
    if (local) {
      response.set("WWW-Authenticate", 'Basic realm="Node-RED", charset="UTF-8"');
    }
    return response.status(401).type("text").send("Sign in to see this page.");
  }

  const adminAuth = { tokenHeader: HEADER, tokens: async (value) => fromHeader(value) };
  if (local) {
    Object.assign(adminAuth, {
      type: "credentials",
      users: async (username) => (username === local.username ? person(local.username, "administrator") : null),
      authenticate: async (username, password) => fromPassword(username, password),
    });
  }

  return { adminAuth, guard, fromHeader, fromRequest };
}

/**
 * @param {string} secret
 * @returns {Record<string, string>} the header the deploy signs its calls to the admin API with
 */
const deployHeader = (secret) => ({ [HEADER]: deployKey(secret) });

module.exports = { createIdentity, deployHeader, HEADER };
