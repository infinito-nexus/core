"use strict";

const createRules = require("../../../../../../files/javascript/sync/erpnext-espocrm");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");
const { ErpNext } = require("./_erpnext");
const { EspoCrm } = require("./_espocrm");

const SETTINGS = {
  erpnext: { url: "https://shop.example", token: "erpnext!" },
  espocrm: { url: "https://crm.example", token: "espocrm!" },
  types: [],
  mark_key: "marks",
  dry_run: false,
};

class World extends Engine {
  constructor({ settings = {}, state } = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings }, state });
    this.erpnext = new ErpNext(() => this.now, { token: SETTINGS.erpnext.token });
    this.espocrm = new EspoCrm(() => this.now, { token: SETTINGS.espocrm.token });
    this.apps = { [SETTINGS.erpnext.url]: this.erpnext, [SETTINGS.espocrm.url]: this.espocrm };
  }

  get customers() {
    return this.erpnext.tables.Customer;
  }

  get addresses() {
    return this.erpnext.tables.Address;
  }

  get people() {
    return this.erpnext.tables.Contact;
  }

  get companies() {
    return this.espocrm.tables.Account;
  }

  get contacts() {
    return this.espocrm.tables.Contact;
  }

  async listed() {
    return (await this.plan()).filter((action) => action.dry_run).map(({ text }) => text);
  }
}

module.exports = { PublicError, SETTINGS, World };
