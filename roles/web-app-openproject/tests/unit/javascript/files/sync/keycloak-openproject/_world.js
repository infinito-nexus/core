"use strict";

const createRules = require("../../../../../../files/javascript/sync/keycloak-openproject");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");
const { OpenProject } = require("../_openproject");
const { Keycloak } = require("./_keycloak");

const BOT = 1;
const PERSON = 2;
const SETTINGS = {
  keycloak: { url: "https://auth.example", realm: "garden", client: "sync-lists", secret: "client-secret" },
  openproject: { url: "https://work.example", token: "work-token" },
  project: { identifier: "people", name: "Coming and going" },
  group: "Care",
  type: "Task",
  limit_per_day: 3,
  ignore: ["robot"],
  lists: {
    start: { title: "Start of {account}", tasks: ["Give {account} a key", "Show the workplace"] },
    end: { title: "Hand-over of {account}", tasks: ["Take the key of {account} back", "Pass the open work on"] },
  },
  dry_run: false,
};

class World extends Engine {
  constructor({ settings = {}, public: open = false } = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings } });
    this.openproject = new OpenProject(() => this.now.toISOString(), { token: SETTINGS.openproject.token, person: BOT });
    this.keycloak = new Keycloak(() => this.now.getTime(), SETTINGS.keycloak);
    this.apps = { [SETTINGS.openproject.url]: this.openproject, [SETTINGS.keycloak.url]: this.keycloak };
    this.project = this.openproject.addProject("people", { public: open, members: [`users/${BOT}`] });
    this.openproject.addGroup(this.project, "Care", [PERSON]);
    this.keycloak.add("anna");
    this.keycloak.add("bert", { enabled: false });
  }

  get lists() {
    const { items } = this.openproject;
    return items
      .filter(({ parent }) => parent === null)
      .map(({ id, subject }) => [subject, items.filter(({ parent }) => parent === id).map((item) => item.subject)]);
  }

  get titles() {
    return this.lists.map(([title]) => title);
  }

  async round() {
    const results = new Map();
    const failed = [];
    for (const action of (await this.plan()).filter((entry) => !entry.dry_run)) {
      await this.rules.apply(action, this.context).then(
        () => results.set(action.key, "done"),
        (error) => {
          results.set(action.key, "error");
          failed.push(error);
        },
      );
    }
    await this.rules.settle(results, this.context);
    return failed.map(({ message }) => message);
  }
}

module.exports = { PERSON, PublicError, SETTINGS, World };
