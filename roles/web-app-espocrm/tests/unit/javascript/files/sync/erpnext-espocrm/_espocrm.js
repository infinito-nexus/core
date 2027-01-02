"use strict";

const OPEN = {
  Account: [
    "name",
    "type",
    "billingAddressStreet",
    "billingAddressCity",
    "billingAddressState",
    "billingAddressPostalCode",
    "billingAddressCountry",
    "phoneNumber",
    "emailAddress",
    "erpnextNumber",
    "vatNumber",
  ],
  Contact: ["firstName", "lastName", "accountId", "phoneNumber", "emailAddress", "erpnextNumber"],
};
const NEEDED = { Account: "name", Contact: "lastName" };

class EspoCrm {
  /**
   * @param {() => Date} now
   * @param {{token: string}} account of the sync
   */
  constructor(now, account) {
    Object.assign(this, { now, account, count: 0, tables: { Account: [], Contact: [] } });
  }

  get #time() {
    return this.now().toISOString().slice(0, 19).replace("T", " ");
  }

  add(scope, values) {
    this.count += 1;
    const row = { id: `e${this.count}`, createdAt: this.#time, modifiedAt: this.#time, ...values };
    this.tables[scope].push(row);
    return row;
  }

  company(name, values = {}) {
    return this.add("Account", { name, ...values });
  }

  contact(account, lastName, values = {}) {
    return this.add("Contact", { lastName, accountId: account?.id ?? null, ...values });
  }

  change(row, values) {
    return Object.assign(row, values, { modifiedAt: this.#time });
  }

  delete(scope, row) {
    this.tables[scope] = this.tables[scope].filter((entry) => entry !== row);
  }

  #list(scope, query) {
    const [size, offset] = [Number(query.get("maxSize")), Number(query.get("offset"))];
    const [name, value] = [query.get("where[0][attribute]"), query.get("where[0][value]")];
    const names = query.get("select").split(",");
    if (size > 200) {
      return { status: 403 };
    }
    const found = this.tables[scope].filter((row) => !name || row[name] === value);
    const list = found.slice(offset, offset + size).map((row) => Object.fromEntries(names.map((column) => [column, row[column] ?? null])));
    return { status: 200, json: { total: found.length, list } };
  }

  #refuses(scope, row) {
    return !row[NEEDED[scope]] || (row.phoneNumber && !/^\+\d{5,15}$/.test(row.phoneNumber));
  }

  answer({ method, path, query, headers, json }) {
    if (headers["X-Api-Key"] !== this.account.token) {
      return { status: 401 };
    }
    const [, , , scope, id] = path.split("/");
    if (method === "GET") {
      return this.#list(scope, query);
    }
    if (Object.keys(json).some((name) => !OPEN[scope].includes(name))) {
      return { status: 403 };
    }
    if (method === "POST" && !headers["X-Skip-Duplicate-Check"] && this.tables[scope].some(({ name }) => name && name === json.name)) {
      return { status: 409 };
    }
    const row = this.tables[scope].find((entry) => entry.id === id);
    if (this.#refuses(scope, { ...row, ...json })) {
      return { status: 400 };
    }
    return { status: 200, json: method === "POST" ? this.add(scope, json) : this.change(row, json) };
  }
}

module.exports = { EspoCrm };
