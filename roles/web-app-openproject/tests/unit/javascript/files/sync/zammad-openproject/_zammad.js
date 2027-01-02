"use strict";

const STATES = { new: 1, open: 2, closed: 4 };
const GROUPS = { Users: 1, Workshop: 2 };

class Zammad {
  /** @param {{token: string}} account of the sync */
  constructor(account) {
    Object.assign(this, { account, tickets: [], articles: [] });
  }

  add({ title, group = "Users", tags = [], priority = "2 normal", state = "new" }) {
    const id = this.tickets.length + 1;
    const ticket = { id, number: String(71000 + id), title, group, tags, priority, state, customer: "dora@example.org" };
    this.tickets.push(ticket);
    this.articles.push({ ticket_id: id, internal: false, body: "Dear all, my name is Dora" });
    return ticket;
  }

  notes(ticket) {
    return this.articles.filter((article) => article.ticket_id === ticket.id && article.internal).map(({ body }) => body);
  }

  delete(ticket) {
    this.tickets = this.tickets.filter((entry) => entry !== ticket);
  }

  #search({ condition, page, per_page: size, expand }) {
    const holds = {
      "ticket.state_id": (ticket, value) => value.includes(STATES[ticket.state]),
      "ticket.group_id": (ticket, value) => value.includes(GROUPS[ticket.group]),
      "ticket.tags": (ticket, value) => value.split(",").some((tag) => ticket.tags.includes(tag)),
    };
    const found = this.tickets.filter((ticket) => Object.entries(condition).every(([name, { value }]) => holds[name](ticket, value)));
    return { status: expand ? 200 : 400, json: found.slice((page - 1) * size, page * size) };
  }

  #article(json) {
    if (!this.tickets.some(({ id }) => id === json.ticket_id)) {
      return { status: 404 };
    }
    this.articles.push(json);
    return { status: 201, json: {} };
  }

  answer({ method, path, headers, json }) {
    if (headers.Authorization !== `Token token=${this.account.token}`) {
      return { status: 401 };
    }
    if (path === "/api/v1/tickets/search") {
      return this.#search(json);
    }
    if (method === "POST") {
      return this.#article(json);
    }
    const ticket = this.tickets.find(({ id }) => id === Number(path.split("/").pop()));
    return ticket ? { status: 200, json: this.articles.filter(({ ticket_id: id }) => id === ticket.id) } : { status: 404 };
  }
}

module.exports = { GROUPS, STATES, Zammad };
