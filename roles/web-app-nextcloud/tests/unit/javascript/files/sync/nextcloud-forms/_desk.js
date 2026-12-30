"use strict";

const ACCOUNT = 7;

class Desk {
  constructor({ token }) {
    Object.assign(this, { login: `Token token=${token}`, groups: ["Service"], refused: [], tickets: [] });
  }

  /** @returns {object} a ticket somebody else opened, for example with a mail */
  ticket(subject) {
    const ticket = { id: this.tickets.length + 1, creator: 99, article: { subject } };
    this.tickets.push(ticket);
    return ticket;
  }

  answer({ method, path, headers, json }) {
    if (headers.Authorization !== this.login) {
      return { status: 401 };
    }
    if (path === "/api/v1/users/me") {
      return { status: 200, json: { id: ACCOUNT } };
    }
    if (path === "/api/v1/tickets/search") {
      const { "article.subject": subject, "ticket.created_by_id": creator } = json.condition;
      const own = creator?.pre_condition === "current_user.id";
      const found = this.tickets.filter((ticket) => ticket.article.subject === subject.value && (!own || ticket.creator === ACCOUNT));
      return { status: 200, json: found.map(({ id }) => ({ id })) };
    }
    if (method !== "POST" || path !== "/api/v1/tickets") {
      return { status: 404 };
    }
    if (!this.groups.includes(json.group) || this.refused.some((mail) => json.customer_id === `guess:${mail}`)) {
      return { status: 422 };
    }
    const ticket = { id: this.tickets.length + 1, creator: ACCOUNT, ...json };
    this.tickets.push(ticket);
    return { status: 201, json: { id: ticket.id } };
  }
}

module.exports = { ACCOUNT, Desk };
