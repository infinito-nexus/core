"use strict";

const { carryOut } = require("./apply");
const { KINDS } = require("./kinds");
const { openproject } = require("./openproject");
const { plan } = require("./plan");
const { keepEqual, readProject } = require("./read");
const { taiga } = require("./taiga");

const NEEDED = [
  "openproject.url",
  "openproject.token",
  "openproject.webhook_secret",
  "openproject.types",
  "taiga.url",
  "taiga.token",
  "taiga.webhook_key",
  "people.openproject",
  "people.taiga",
  "statuses",
  "file_megabytes",
  "recheck_seconds",
];

module.exports = (helpers) => {
  const { PublicError, signed } = helpers;
  const steps = carryOut(helpers);
  const connect = (settings) => ({ left: openproject(helpers, settings.openproject), right: taiga(helpers, settings.taiga) });

  function check(settings) {
    const missing = NEEDED.filter((path) => !path.split(".").reduce((value, part) => value?.[part], settings));
    if (missing.length > 0) {
      throw new PublicError(`Missing settings: ${missing.join(", ")}`);
    }
    for (const app of ["openproject", "taiga"]) {
      const names = settings.projects.map((project) => project[app]);
      if (names.some((name) => !name) || new Set(names).size !== names.length) {
        throw new PublicError(`Every project that is switched on needs a name of its own in ${app}`);
      }
    }
  }

  async function read(context) {
    const { settings, state } = context;
    const clients = connect(settings);
    const pairs = {};
    for (const kind of Object.keys(KINDS)) {
      pairs[kind] = await state.pairs(kind);
    }
    const projects = [];
    for (const entry of settings.projects) {
      projects.push(await readOne(clients, context, pairs, entry).catch((error) => ({ key: entry.openproject, error })));
    }
    if (projects.length > 0 && projects.every(({ error }) => error)) {
      throw projects[0].error;
    }
    return { projects };
  }

  async function readOne(clients, context, pairs, entry) {
    const project = await readProject(clients, context, pairs, entry);
    if (!context.settings.dry_run) {
      await keepEqual(project, context);
    }
    return project;
  }

  const apply = async (action, { settings, state }) => steps[action.do](connect(settings), action, state);

  function notice({ headers, body }, settings) {
    const fromTaiga = headers["x-taiga-webhook-signature"];
    if (fromTaiga) {
      return signed({ algorithm: "sha1", secret: settings.taiga.webhook_key, body, signature: fromTaiga });
    }
    const [algorithm, signature] = String(headers["x-op-signature"] ?? "").split("=");
    return algorithm === "sha1" && signed({ algorithm, secret: settings.openproject.webhook_secret, body, signature });
  }

  return { apply, check, notice, plan, read };
};
