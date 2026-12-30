"use strict";

const FIELDS = [
  "code",
  "event",
  "status",
  "last_modified",
  "payments.state",
  "payments.payment_date",
  "refunds.state",
  "refunds.amount",
  "positions.item",
  "positions.variation",
  "positions.price",
  "positions.tax_rate",
  "positions.tax_value",
  "fees.fee_type",
  "fees.description",
  "fees.value",
  "fees.tax_rate",
  "fees.tax_value",
];

/**
 * The part of Pretix this sync uses. The list of orders names every field it wants, so no name, address or answer of a
 * buyer ever reaches the engine.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, token: string, organizer: string, language: string}} settings
 */
function pretix({ request }, { url, token, organizer, language }) {
  const headers = { Authorization: `Token ${token}` };
  const ask = (path, query) => request(`${url}/api/v1/organizers/${encodeURIComponent(organizer)}/${path}/?${new URLSearchParams(query)}`, { headers });
  const word = (name) => name[language] ?? Object.values(name)[0];

  async function pages(path, query) {
    const results = [];
    let first;
    let more = true;
    for (let page = 1; more; page += 1) {
      const answer = await ask(path, [...query, ["page", page]]);
      first ??= answer;
      results.push(...answer.json.results);
      more = Boolean(answer.json.next);
    }
    return { results, at: first.headers["x-page-generated"] };
  }

  /** @returns {Promise<{orders: object[], at: string}>} the orders that changed since then, and when Pretix looked */
  async function orders(since) {
    const query = [["testmode", "false"], ["ordering", "datetime"], ["modified_since", since], ...FIELDS.map((field) => ["include", field])];
    const { results, at } = await pages("orders", query);
    return { orders: [...new Map(results.map((order) => [`${order.event} ${order.code}`, order])).values()], at };
  }

  /** @returns {Promise<{name: string, currency: string, named: Function}>} an event with the names of its products */
  async function event(slug) {
    const path = `events/${encodeURIComponent(slug)}`;
    const [{ json }, { results }] = await Promise.all([ask(path, []), pages(`${path}/items`, [])]);
    const items = new Map(results.map((item) => [item.id, item]));
    const named = (id, variation) => {
      const item = items.get(id);
      const kind = item?.variations.find((entry) => entry.id === variation);
      return [item ? word(item.name) : `Product ${id}`, ...(kind ? [word(kind.value)] : [])].join(", ");
    };
    return { name: word(json.name), currency: json.currency, named };
  }

  const linkTo = (slug, code) => `${url}/control/event/${organizer}/${slug}/orders/${code}/`;

  return { event, linkTo, orders };
}

module.exports = { pretix };
