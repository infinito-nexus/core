"use strict";

const PAGE = 200;

/**
 * The part of Keycloak this sync uses. Its accounts of programs are not in the list it gives out.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, realm: string, client: string, secret: string}} settings
 */
function keycloak({ request }, { url, realm, client, secret }) {
  async function token() {
    const { json } = await request(`${url}/realms/${realm}/protocol/openid-connect/token`, {
      method: "POST",
      headers: { Authorization: `Basic ${Buffer.from(`${client}:${secret}`).toString("base64")}` },
      body: new URLSearchParams({ grant_type: "client_credentials" }),
    });
    return json.access_token;
  }

  /** @returns {Promise<Array<{id: string, name: string, locked: boolean, created: number}>>} nothing else about a person is kept */
  async function accounts() {
    const headers = { Authorization: `Bearer ${await token()}` };
    const found = new Map();
    for (let first = 0; ; first += PAGE) {
      const query = new URLSearchParams({ briefRepresentation: true, first, max: PAGE });
      const { json } = await request(`${url}/admin/realms/${realm}/users?${query}`, { headers });
      json.forEach(({ id, username, enabled, createdTimestamp }) => found.set(id, { id, name: username, locked: !enabled, created: createdTimestamp }));
      if (json.length < PAGE) {
        return [...found.values()];
      }
    }
  }

  return { accounts };
}

module.exports = { keycloak };
