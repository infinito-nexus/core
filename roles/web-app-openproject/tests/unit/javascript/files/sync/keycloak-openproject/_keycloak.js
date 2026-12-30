"use strict";

const TOKEN = "access-token";
const refused = { status: 401, json: null };

class Keycloak {
  /**
   * @param {() => number} clock
   * @param {{realm: string, client: string, secret: string}} access of the sync
   */
  constructor(clock, access) {
    Object.assign(this, { clock, access, accounts: [], next: 0 });
  }

  add(username, { enabled = true } = {}) {
    this.next += 1;
    const account = { id: `account-${this.next}`, username, enabled, createdTimestamp: this.clock() };
    this.accounts.push({ ...account, email: `${username}@example.org`, firstName: "Given", lastName: "Family" });
    return this.accounts.at(-1);
  }

  delete(account) {
    this.accounts = this.accounts.filter((entry) => entry !== account);
  }

  answer({ method, path, query, headers, body }) {
    const { realm, client, secret } = this.access;
    if (method === "POST" && path === `/realms/${realm}/protocol/openid-connect/token`) {
      const known = headers.Authorization === `Basic ${Buffer.from(`${client}:${secret}`).toString("base64")}`;
      return known && body.get("grant_type") === "client_credentials" ? { status: 200, json: { access_token: TOKEN } } : refused;
    }
    if (method !== "GET" || path !== `/admin/realms/${realm}/users` || headers.Authorization !== `Bearer ${TOKEN}`) {
      return refused;
    }
    const first = Number(query.get("first"));
    const page = this.accounts.toSorted((one, two) => one.username.localeCompare(two.username)).slice(first, first + Number(query.get("max")));
    return { status: 200, json: page };
  }
}

module.exports = { Keycloak };
