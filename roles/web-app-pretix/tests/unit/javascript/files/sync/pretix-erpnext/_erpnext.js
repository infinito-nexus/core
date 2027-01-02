"use strict";

const COMPANY = {
  name: "Club",
  abbr: "CL",
  default_currency: "EUR",
  default_income_account: "Sales - CL",
  cost_center: "Main - CL",
};
const DEFAULT_TAX = { charge_type: "On Net Total", account_head: "VAT 19% - CL", tax_amount: 1 };
const PAGE = 20;
const cents = (value) => Math.round(value * 100);

class ErpNext {
  /** @param {{token: string}} account of the sync */
  constructor(account) {
    Object.assign(this, { account, invoices: [], notes: [], customers: ["Ticket sales"], accounts: ["VAT 19% - CL", "VAT 7% - CL"] });
  }

  /** @returns {object[]} the documents of an order, its credit notes included */
  of(number) {
    return this.invoices.filter(({ pretix_order: held }) => held === number || held.startsWith(`${number}/`));
  }

  notesOf({ name }) {
    return this.notes.filter(({ document }) => document === name).map(({ content }) => content);
  }

  book(invoice) {
    invoice.docstatus = 1;
  }

  /** A person cancels a booked invoice and corrects it; the new one keeps the number of the order. */
  amend(invoice) {
    invoice.docstatus = 2;
    const next = { ...structuredClone(invoice), name: `${invoice.name}-1`, amended_from: invoice.name, docstatus: 0 };
    this.invoices.push(next);
    return next;
  }

  remove(invoice) {
    this.invoices = this.invoices.filter((entry) => entry !== invoice);
  }

  #insert(doc) {
    const known = this.customers.includes(doc.customer) && doc.taxes.every(({ account_head: head }) => this.accounts.includes(head));
    const wrongSign = doc.items.some(({ qty, rate }) => (doc.is_return ? qty > 0 : qty < 0) || rate < 0);
    if (!known || wrongSign || (doc.is_return && !this.invoices.some(({ name, docstatus }) => name === doc.return_against && docstatus === 1))) {
      return { status: 417 };
    }
    const taxes = doc.taxes.length > 0 ? doc.taxes : [DEFAULT_TAX];
    const net = doc.items.reduce((sum, { qty, rate }) => sum + qty * cents(rate), 0);
    const total = net + taxes.reduce((sum, { tax_amount: tax }) => sum + cents(tax), 0);
    const saved = { ...doc, taxes, name: `ACC-SINV-${this.invoices.length + 1}`, docstatus: 0, grand_total: total / 100 };
    this.invoices.push(saved);
    return { status: 200, json: { data: saved } };
  }

  answer({ headers, method, path, query, json }) {
    const { token } = this.account;
    if (headers.Authorization !== `token ${token.slice(0, token.length / 2)}:${token.slice(token.length / 2)}`) {
      return { status: 401 };
    }
    const routes = {
      "GET /api/resource/Company/Club": () => ({ status: 200, json: { data: COMPANY } }),
      "GET /api/resource/Sales%20Invoice": () => {
        const tests = {
          "=": (held, given) => held === given,
          "<": (held, given) => held < given,
          like: (held, given) => String(held).startsWith(given.replace(/%$/, "")),
        };
        const filters = JSON.parse(query.get("filters"));
        const rows = this.invoices.filter((row) => filters.every(([field, test, given]) => tests[test](row[field], given)));
        const asked = query.has("limit_page_length") ? Number(query.get("limit_page_length")) : PAGE;
        const page = asked === 0 ? rows.length : asked;
        const fields = JSON.parse(query.get("fields"));
        return { status: 200, json: { data: rows.slice(0, page).map((row) => Object.fromEntries(fields.map((field) => [field, row[field]]))) } };
      },
      "POST /api/resource/Sales%20Invoice": () => this.#insert(json),
      "GET /api/method/frappe.desk.form.load.getdoc": () => {
        const comments = this.notes.filter(({ document }) => document === query.get("name")).map(({ content }) => ({ content: `<p>${content}</p>` }));
        return { status: 200, json: { docs: this.invoices.filter(({ name }) => name === query.get("name")), docinfo: { comments } } };
      },
      "POST /api/method/frappe.desk.form.utils.add_comment": () => {
        this.notes.push({ document: json.reference_name, content: json.content });
        return { status: 200, json: { message: {} } };
      },
    };
    return routes[`${method} ${path}`]?.() ?? { status: 403 };
  }
}

module.exports = { ErpNext };
