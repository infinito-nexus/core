"use strict";

const { NEW } = require("./match");
const { mail, phone, street, text, vat } = require("./values");

const PAGE = 200;
const SCOPES = { company: "Account", contact: "Contact" };
const NAMES = {
  company: {
    name: "name",
    street: "billingAddressStreet",
    town: "billingAddressCity",
    state: "billingAddressState",
    postcode: "billingAddressPostalCode",
    country: "billingAddressCountry",
    phone: "phoneNumber",
    mail: "emailAddress",
  },
  contact: { firstName: "firstName", lastName: "lastName", phone: "phoneNumber", mail: "emailAddress" },
};
const MORE = { company: ["vatNumber", "type"], contact: ["accountId"] };
const COMMON = ["id", "erpnextNumber", "createdAt", "modifiedAt"];
const NEEDED = { company: ["name"], contact: ["lastName"] };

const numberOf = (value) => (text(value).toLowerCase() === NEW ? NEW : text(value));
const instant = (time) => Date.parse(`${time.replace(" ", "T")}Z`);

/**
 * @param {string} kind
 * @param {Record<string, string>} writes
 * @returns {Record<string, string>} why a value cannot be stored, by field
 */
function refuses(kind, writes) {
  const empty = NEEDED[kind].filter((name) => writes[name] === "").map((name) => [name, "EspoCRM needs a value"]);
  const number = writes.phone && !/^\+\d+$/.test(writes.phone) ? [["phone", "EspoCRM needs a number with its country code"]] : [];
  return Object.fromEntries([...empty, ...number]);
}

/**
 * The part of EspoCRM this sync uses.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, token: string}} settings
 * @param {object} rules
 * @param {string[]} rules.types the types of a company that may be created in ERPNext; none means every type
 * @param {(value: unknown) => string} rules.country the name ERPNext gives a country
 */
function espocrm({ request }, { url, token }, { types, country }) {
  const headers = { "X-Api-Key": token };
  const ask = async (path, options = {}) =>
    (await request(`${url}/api/v1/${path}`, { ...options, headers: { ...headers, ...options.headers } })).json;

  async function list(kind, attribute, value) {
    const found = [];
    for (let total = 1; found.length < total; ) {
      const query = new URLSearchParams({
        select: [...COMMON, ...Object.values(NAMES[kind]), ...MORE[kind]].join(","),
        orderBy: "createdAt",
        order: "asc",
        maxSize: PAGE,
        offset: found.length,
        ...(attribute ? { "where[0][type]": "equals", "where[0][attribute]": attribute, "where[0][value]": value } : {}),
      });
      const page = await ask(`${SCOPES[kind]}?${query}`);
      found.push(...page.list);
      total = page.list.length === 0 ? 0 : page.total;
    }
    return found;
  }

  const clean = { street, country, phone, mail };

  function entryOf(kind, row) {
    const values = Object.fromEntries(Object.entries(NAMES[kind]).map(([name, attribute]) => [name, (clean[name] ?? text)(row[attribute])]));
    return {
      id: row.id,
      number: numberOf(row.erpnextNumber),
      proof: vat(row.vatNumber),
      fresh: kind === "contact" || types.length === 0 || types.includes(row.type),
      companies: row.accountId ? [row.accountId] : [],
      values,
      changed: instant(row.modifiedAt ?? row.createdAt),
    };
  }

  const attributes = (kind, writes) => Object.fromEntries(Object.entries(writes).map(([name, value]) => [NAMES[kind][name], value]));

  async function create(kind, { number, values, company }) {
    const json = { ...attributes(kind, values), erpnextNumber: number, ...(company ? { accountId: company } : {}) };
    const made = await ask(SCOPES[kind], { method: "POST", headers: { "X-Skip-Duplicate-Check": "true" }, json });
    return made.id;
  }

  async function write(kind, { id }, writes, number) {
    const json = { ...attributes(kind, writes), ...(number === undefined ? {} : { erpnextNumber: number }) };
    if (Object.keys(json).length > 0) {
      await ask(`${SCOPES[kind]}/${id}`, { method: "PUT", json });
    }
  }

  return {
    all: async (kind) => (await list(kind)).map((row) => entryOf(kind, row)),
    create,
    numbered: async (kind, number) => (await list(kind, "erpnextNumber", number))[0]?.id,
    one: async (kind, id) => (await list(kind, "id", id)).map((row) => entryOf(kind, row))[0],
    write,
  };
}

module.exports = { espocrm, refuses };
