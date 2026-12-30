"use strict";

const { createHmac } = require("node:crypto");

const createRules = require("../../../../../../files/javascript/sync/alarms/index");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");

const SETTINGS = {
  key: "shared",
  keep_days: 7,
  dry_run: false,
  telegram: { url: "https://telegram.example", token: "123:hidden", to: "42" },
  matrix: { url: "https://matrix.example", token: "matrix-token", to: "!room:example" },
};

class Messenger {
  constructor() {
    this.statuses = [];
    this.messages = [];
  }

  answer({ json, path }) {
    const status = this.statuses.shift() ?? 200;
    if (status !== 502) {
      this.messages.push({ json, path });
    }
    return { status };
  }
}

class World extends Engine {
  constructor(settings = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings } });
    this.telegram = new Messenger();
    this.matrix = new Messenger();
    this.apps = { [SETTINGS.telegram.url]: this.telegram, [SETTINGS.matrix.url]: this.matrix };
  }

  notice(changes = {}, key = SETTINGS.key) {
    const alarm = { id: "a1", unit: "svc-bkp.service", server: "host-1", level: "critical", at: this.now.toISOString(), ways: ["telegram", "matrix"], ...changes };
    const body = Buffer.from(JSON.stringify(alarm));
    return { body, headers: { "x-alarm-signature": createHmac("sha256", key).update(body).digest("hex") } };
  }

  async pass(changes) {
    const notice = this.notice(changes);
    await this.rules.receive(notice, this.context);
    await this.tryRun();
    return this.rules.answer(notice, this.context);
  }

  async tryRun() {
    for (const action of await this.plan()) {
      await this.rules.apply(action, this.context).catch(() => {});
    }
  }
}

module.exports = { PublicError, SETTINGS, World };
