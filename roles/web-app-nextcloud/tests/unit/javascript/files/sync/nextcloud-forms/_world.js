"use strict";

const { join } = require("node:path");

const ROOT = join(__dirname, "../../../../../../../..");
const SYNC = join(ROOT, "roles/web-app-nextcloud/files/javascript/sync/nextcloud-forms");
const { Engine } = require(join(ROOT, "tests/unit/javascript/utils/sync-engine"));
const { Cloud } = require("./_cloud");
const { Crm } = require("./_crm");
const { Desk } = require("./_desk");

const NOTICE = "Your answer becomes a ticket at our service desk.";
const QUESTIONS = [
  { id: 1, name: "topic", text: "What is it about?" },
  { id: 2, name: "mail", text: "Your mail address" },
  { id: 3, name: "", text: "Tell us more" },
];
const PEOPLE = [
  { id: 1, name: "", text: "First name" },
  { id: 2, name: "", text: "Last name" },
  { id: 3, name: "", text: "Mail" },
  { id: 4, name: "", text: "Phone" },
  { id: 5, name: "", text: "Wishes" },
];
const COMMON = { nextcloud: { url: "https://cloud.example", account: "sync-forms", token: "cloud-token" } };
const FORM = { owner: "anna", title: "Ask us", notice: NOTICE, limit_per_day: 3 };
const SETTINGS = {
  zammad: {
    ...COMMON,
    target: "zammad",
    zammad: { url: "https://desk.example", token: "desk-token" },
    forms: [{ ...FORM, group: "Service", fields: { title: "topic", mail: "Your mail address", text: ["Tell us more"] } }],
  },
  espocrm: {
    ...COMMON,
    target: "espocrm",
    espocrm: { url: "https://crm.example", token: "crm-token" },
    forms: [
      {
        ...FORM,
        fields: { firstName: "First name", lastName: "Last name", emailAddress: "Mail", phoneNumber: "Phone", description: ["Wishes"] },
      },
    ],
  },
};

/** @returns {Engine & {cloud: Cloud, desk: Desk, crm: Crm}} every application and the rules between them */
function world(target, changes = {}) {
  const settings = structuredClone({ ...SETTINGS[target], ...changes });
  const engine = new Engine(require(SYNC), { settings });
  const cloud = new Cloud(() => engine.now, settings.nextcloud);
  const desk = new Desk({ token: "desk-token" });
  const crm = new Crm({ token: "crm-token" });
  engine.apps = { "https://cloud.example": cloud, "https://desk.example": desk, "https://crm.example": crm };
  return Object.assign(engine, { cloud, desk, crm });
}

/** @returns {Promise<{engine: object, form: object}>} a form that says where its answers go, seen by the sync once */
async function open(target, changes) {
  const engine = world(target, changes);
  const questions = structuredClone(target === "zammad" ? QUESTIONS : PEOPLE);
  const form = engine.cloud.form({ description: `Write to us.\n${NOTICE}`, questions });
  await engine.run();
  engine.later();
  return { engine, form };
}

module.exports = { NOTICE, QUESTIONS, SETTINGS, SYNC, open, world };
