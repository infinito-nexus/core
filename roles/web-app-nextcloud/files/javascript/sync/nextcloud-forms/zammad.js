"use strict";

const { address, letter } = require("./table");

/**
 * Tickets in Zammad.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, token: string}} settings
 */
function zammad({ request }, { url, token }) {
  const headers = { Authorization: `Token token=${token}` };
  const ask = async (path, json) => (await request(`${url}/api/v1/${path}`, { headers, ...(json ? { method: "POST", json } : {}) })).json;

  /**
   * Only tickets the account opened itself count, because everybody can mail Zammad a subject that looks like a mark.
   *
   * @returns {Promise<string|undefined>} the ticket whose first message carries the mark
   */
  async function find(mark) {
    const condition = {
      "article.subject": { operator: "is", value: mark },
      "ticket.created_by_id": { operator: "is", pre_condition: "current_user.id" },
    };
    const [ticket] = await ask("tickets/search", { condition, expand: true, page: 1, per_page: 1 });
    return ticket && String(ticket.id);
  }

  /** The first message is a note, because Zammad answers every other kind by itself, to an address nobody has checked. */
  async function write(action) {
    const { mark, values, wanted } = action;
    const article = { type: "note", sender: "Customer", internal: false, content_type: "text/plain", subject: mark, body: letter(action) };
    const create = async (customer) =>
      String((await ask("tickets", { title: values.title || mark, group: wanted.group, customer_id: customer, article })).id);
    const createWithoutCustomer = async () => create((await ask("users/me")).id);
    const mail = address(values.mail);
    if (!mail) {
      return createWithoutCustomer();
    }
    try {
      return await create(`guess:${mail}`);
    } catch (error) {
      if (error.status !== 422) {
        throw error;
      }
      return createWithoutCustomer();
    }
  }

  return { find, write };
}

module.exports = {
  zammad: { connect: zammad, makes: "ticket", needs: ["title", "mail"], takes: [], text: "text", extra: ["group"], most: { line: 250, text: 20_000 } },
};
