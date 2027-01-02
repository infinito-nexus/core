"use strict";

const { join } = require("node:path");

const ROOT = join(__dirname, "../../../../../../../..");
const SYNC = join(ROOT, "roles/web-app-pretix/files/javascript/sync/pretix-erpnext");
const { Engine } = require(join(ROOT, "tests/unit/javascript/utils/sync-engine"));
const { ErpNext } = require("./_erpnext");
const { Pretix } = require("./_pretix");

const SETTINGS = {
  since: "2026-01-01",
  pretix: { url: "https://tickets.example", token: "pretix-token", organizer: "club", language: "en" },
  erpnext: {
    url: "https://books.example",
    token: "keykeysecsec",
    company: "Club",
    customer: "Ticket sales",
    unit: "Unit",
    taxes: [
      { rate: 19, account: "VAT 19%" },
      { rate: 7, account: "VAT 7%" },
    ],
  },
};

/** @returns {Engine & {shop: Pretix, books: ErpNext}} both applications and the rules between them */
function world(changes = {}) {
  const settings = structuredClone({ ...SETTINGS, ...changes });
  const engine = new Engine(require(SYNC), { settings });
  const shop = new Pretix(() => engine.now, settings.pretix);
  const books = new ErpNext(settings.erpnext);
  engine.apps = { [settings.pretix.url]: shop, [settings.erpnext.url]: books };
  return Object.assign(engine, { shop, books });
}

module.exports = { SETTINGS, SYNC, world };
