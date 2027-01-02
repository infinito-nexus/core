"use strict";

const createRules = require("../../../../../../files/javascript/sync/openproject-taiga");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");
const { OpenProject } = require("../_openproject");
const { Taiga } = require("./_taiga");

const BOT = 1;
const PERSON = 2;
const ANNA = { openproject: 2, taiga: 12 };
const BERT = { openproject: 3, taiga: 13 };
const STATUSES = [
  { openproject: "Closed", taiga: "Done" },
  { openproject: "On hold", taiga: "Ready" },
  { openproject: "Closed", taiga: "Archived" },
];
const SETTINGS = {
  openproject: {
    url: "https://left.example",
    token: "left-token",
    webhook_secret: "left-secret",
    types: { epic: "Epic", story: "User story", task: "Task", issue: "Bug" },
  },
  taiga: { url: "https://right.example", token: "right-token", webhook_key: "right-key" },
  statuses: {
    epic: STATUSES,
    story: STATUSES,
    task: [{ openproject: "On hold", taiga: "Needs Info" }],
    issue: [{ openproject: "On hold", taiga: "Postponed" }],
  },
  people: { openproject: { anna: 2, bert: 3 }, taiga: { anna: 12, bert: 13, carl: 14 } },
  projects: [{ openproject: "garden", taiga: "team-garden" }],
  file_megabytes: 1,
  recheck_seconds: 3600,
  dry_run: false,
};

class World extends Engine {
  constructor({ settings = {}, state } = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings }, state });
    const clock = () => this.now.toISOString();
    this.openproject = new OpenProject(clock, { token: SETTINGS.openproject.token, person: BOT });
    this.taiga = new Taiga(clock, { token: SETTINGS.taiga.token, person: BOT });
    this.apps = { [SETTINGS.openproject.url]: this.openproject, [SETTINGS.taiga.url]: this.taiga };
    this.garden = {
      left: this.openproject.addProject("garden", { public: false, members: ["users/1", "users/2", "users/3", "groups/9"] }),
      right: this.taiga.addProject("team-garden", { is_private: true, members: [{ id: 1 }, { id: 12 }, { id: 13 }] }),
    };
  }

  titles(app) {
    return this[app].items.map((item) => `${item.subject}: ${item.status}`);
  }
}

module.exports = { ANNA, BERT, BOT, PERSON, PublicError, SETTINGS, World };
