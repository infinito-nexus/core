"use strict";

const PAGE = 100;

/**
 * The part of Zammad this sync uses.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, token: string, states: number[], groups: Record<string, number>}} settings
 *   states and groups as the deploy found them, because only an administrator may list them
 */
function zammad({ request }, { url, token, states, groups }) {
  const headers = { Authorization: `Token token=${token}` };
  const ask = async (path, options = {}) => (await request(`${url}/api/v1/${path}`, { headers, ...options })).json;

  /** @returns {Promise<{id: string, number: string, title: string, priority: string}[]>} the tickets of a rule nobody closed */
  async function open({ tag, group }) {
    const condition = {
      "ticket.state_id": { operator: "is", value: states },
      ...(tag ? { "ticket.tags": { operator: "contains one", value: tag } } : {}),
      ...(group ? { "ticket.group_id": { operator: "is", value: [groups[group]] } } : {}),
    };
    const found = [];
    for (let page = 1; found.length === (page - 1) * PAGE; page += 1) {
      const json = { condition, expand: true, sort_by: "id", order_by: "asc", page, per_page: PAGE };
      found.push(...(await ask("tickets/search", { method: "POST", json })));
    }
    return found.map(({ id, number, title, priority }) => ({ id: String(id), number, title, priority }));
  }

  /** @returns {Promise<number>} how many internal notes of a ticket are exactly this text */
  async function told(ticket, text) {
    const articles = await ask(`ticket_articles/by_ticket/${ticket}`);
    return articles.filter(({ internal, body }) => internal && body === text).length;
  }

  const tell = (ticket, body) =>
    ask("ticket_articles", { method: "POST", json: { ticket_id: Number(ticket), type: "note", internal: true, content_type: "text/plain", body } });

  return { open, tell, told };
}

module.exports = { zammad };
