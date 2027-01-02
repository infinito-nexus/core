"use strict";

const createRules = require("../../../../../../files/javascript/sync/zammad-openproject");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");
const { OpenProject } = require("../_openproject");
const { GROUPS, STATES, Zammad } = require("./_zammad");

const PERSON = 2;
const SETTINGS = {
  openproject: { url: "https://work.example", token: "work-token" },
  zammad: { url: "https://help.example", token: "help-token", states: [STATES.new, STATES.open], groups: GROUPS },
  type: "Task",
  priorities: [
    { zammad: "1 low", openproject: "Low" },
    { zammad: "2 normal", openproject: "Normal" },
    { zammad: "3 high", openproject: "High" },
  ],
  rules: [{ tag: "development", project: "garden" }],
  dry_run: false,
};

class World extends Engine {
  constructor({ settings = {}, state, public: open = false } = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings }, state });
    this.openproject = new OpenProject(() => this.now.toISOString(), { token: SETTINGS.openproject.token, person: 1 });
    this.zammad = new Zammad({ token: SETTINGS.zammad.token });
    this.apps = { [SETTINGS.openproject.url]: this.openproject, [SETTINGS.zammad.url]: this.zammad };
    this.garden = this.openproject.addProject("garden", { public: open, members: [] });
  }
}

module.exports = { PERSON, PublicError, SETTINGS, World };
