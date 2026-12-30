"use strict";

const FITS = {
  equals: (value, wanted) => value === wanted,
  startsWith: (value, wanted) => (value ?? "").startsWith(wanted),
};
const MAIL = /^[\w.+-]+@[\w-]+(\.[\w-]+)+$/;

class Crm {
  constructor({ token }) {
    Object.assign(this, { token, rows: { Contact: [], Note: [] } });
  }

  get contacts() {
    return this.rows.Contact;
  }

  get notes() {
    return this.rows.Note;
  }

  add(scope, values) {
    const row = { id: `${scope.toLowerCase()}${this.rows[scope].length + 1}`, ...values };
    this.rows[scope].push(row);
    return row;
  }

  answer({ method, path, query, headers, json }) {
    if (headers["X-Api-Key"] !== this.token) {
      return { status: 401 };
    }
    const [, scope] = /^\/api\/v1\/(Contact|Note)$/.exec(path) ?? [];
    if (!scope) {
      return { status: 403 };
    }
    if (method === "GET") {
      const fits = FITS[query.get("where[0][type]")];
      const list = this.rows[scope].filter((row) => fits(row[query.get("where[0][attribute]")], query.get("where[0][value]")));
      return { status: 200, json: { total: list.length, list: list.slice(0, Number(query.get("maxSize"))) } };
    }
    if (scope === "Contact" && this.#refuses(json)) {
      return { status: 400 };
    }
    const sameName = ({ firstName, lastName }) => firstName === json.firstName && lastName === json.lastName;
    if (scope === "Contact" && headers["X-Skip-Duplicate-Check"] !== "true" && this.contacts.some(sameName)) {
      return { status: 409 };
    }
    return { status: 200, json: this.add(scope, json) };
  }

  #refuses({ lastName, emailAddress, phoneNumber }) {
    return !lastName || (emailAddress !== undefined && !MAIL.test(emailAddress)) || (phoneNumber !== undefined && !/^\+\d+$/.test(phoneNumber));
  }
}

module.exports = { Crm };
