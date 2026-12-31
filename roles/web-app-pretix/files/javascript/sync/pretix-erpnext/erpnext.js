"use strict";

const { NAME_LENGTH } = require("./order");

const DOCTYPE = "Sales Invoice";
const BOOKED = 1;
const CANCELLED = 2;
const INVALID = 417;

/**
 * The part of ERPNext this sync uses. It writes drafts only; the account has no right to book one.
 *
 * @param {{PublicError: typeof Error, request: Function}} helpers
 * @param {{url: string, token: string, company: string, customer: string, unit: string, taxes: {rate: number, account: string}[]}} settings
 *   token: API key and API secret, one after the other in equal halves
 */
function erpnext({ PublicError, request }, { url, token, company, customer, unit, taxes }) {
  const half = token.length / 2;
  const headers = { Authorization: `token ${token.slice(0, half)}:${token.slice(half)}` };
  const ask = async (path, options = {}) => (await request(`${url}/api/${path}`, { headers, ...options })).json;
  const refuse = (text) => Object.assign(new PublicError(text), { transient: false });

  async function list(...filters) {
    const query = new URLSearchParams({
      fields: JSON.stringify(["name", "docstatus", "pretix_order"]),
      filters: JSON.stringify(filters),
      limit_page_length: "0",
    });
    return (await ask(`resource/${encodeURIComponent(DOCTYPE)}?${query}`)).data;
  }

  /** @returns {Promise<{name: string, booked: boolean}|undefined>} the document with this number nobody cancelled */
  async function find(number) {
    const [row] = await list(["pretix_order", "=", number], ["docstatus", "<", CANCELLED]);
    return row && { name: row.name, booked: row.docstatus === BOOKED };
  }

  /** @returns {Promise<Set<string>>} the numbers with this beginning whose document nobody cancelled */
  async function numbers(beginning) {
    const rows = await list(["pretix_order", "like", `${beginning}%`], ["docstatus", "<", CANCELLED]);
    return new Set(rows.map((row) => row.pretix_order));
  }

  function taxRows(lines, abbreviation, sign) {
    const row = (account, tax) => ({
      charge_type: "Actual",
      account_head: `${account} - ${abbreviation}`,
      description: account,
      tax_amount: (sign * tax) / 100,
    });
    const taxed = Map.groupBy(
      lines.filter(({ tax }) => tax !== 0),
      ({ rate }) => rate,
    );
    const rows = [...taxed].map(([rate, same]) => {
      const entry = taxes.find((tax) => Number(tax.rate) === rate);
      if (!entry) {
        throw refuse(`The settings name no account for a tax of ${rate} %`);
      }
      return row(
        entry.account,
        same.reduce((sum, { tax, quantity }) => sum + tax * quantity, 0),
      );
    });
    return rows.length > 0 ? rows : [row(taxes[0].account, 0)];
  }

  /**
   * @param {object} draft
   * @param {string} draft.number kept in a field of its own, so that a second try finds the first one
   * @param {object[]} draft.lines
   * @param {{name: string, currency: string}} draft.event
   * @param {string} draft.remarks
   * @param {string} [draft.against] the invoice a credit note belongs to
   */
  async function write({ number, lines, event, remarks, against }) {
    const books = (await ask(`resource/Company/${encodeURIComponent(company)}`)).data;
    if (books.default_currency !== event.currency) {
      throw refuse(`The event sells in ${event.currency}, but the books are kept in ${books.default_currency}`);
    }
    const sign = against ? -1 : 1;
    const doc = {
      company,
      customer,
      currency: event.currency,
      pretix_order: number,
      remarks,
      ...(against ? { is_return: 1, return_against: against } : {}),
      items: lines.map(({ name, gross, tax, quantity }) => ({
        item_name: name.slice(0, NAME_LENGTH),
        description: `${event.name}: ${name}`,
        qty: sign * quantity,
        uom: unit,
        rate: (gross - tax) / 100,
        income_account: books.default_income_account,
        cost_center: books.cost_center,
      })),
      taxes: taxRows(lines, books.abbr, sign),
    };
    try {
      await ask(`resource/${encodeURIComponent(DOCTYPE)}`, { method: "POST", json: doc });
    } catch (error) {
      if (error.status !== INVALID) {
        throw error;
      }
      const accounts = doc.taxes.map(({ account_head: account }) => account).join(", ");
      throw refuse(`ERPNext refuses the draft. It needs the customer ${customer}, the unit ${unit} and the accounts ${accounts}`);
    }
  }

  /** @returns {Promise<{doc: object, notes: string[]}>} */
  async function open(name) {
    const query = new URLSearchParams({ doctype: DOCTYPE, name });
    const { docs, docinfo } = await ask(`method/frappe.desk.form.load.getdoc?${query}`);
    return { doc: docs[0], notes: docinfo.comments.map(({ content }) => content) };
  }

  /** @returns {Promise<boolean>} whether a note of the document begins with this mark */
  const told = async (name, mark) => (await open(name)).notes.some((content) => content.includes(`${mark}: `));

  /**
   * @param {string} number of an order
   * @param {string} name of its invoice
   * @returns {Promise<{step: number, items: {name: string, net: number, quantity: number}[], tax: number, texts: string[]}>} the last
   *   change the documents tell of, what they hold together, in cents, and what stands in them for a person
   */
  async function held(number, name) {
    const prefix = `${number}/`;
    const credits = (await list(["pretix_order", "like", `${prefix}%`])).filter((row) => row.pretix_order.startsWith(prefix));
    const valid = credits.filter(({ docstatus }) => docstatus !== CANCELLED);
    const documents = [];
    for (const each of [name, ...valid.map((credit) => credit.name)]) {
      documents.push(await open(each));
    }
    const notes = documents[0].notes;
    const steps = notes.flatMap((content) => content.split(prefix).slice(1)).concat(credits.map((row) => row.pretix_order.slice(prefix.length)));
    return {
      step: Math.max(1, ...steps.map((step) => Number.parseInt(step, 10)).filter(Number.isInteger)),
      items: documents.flatMap(({ doc }) => doc.items.map(({ item_name: item, rate, qty }) => ({ name: item, net: Math.round(rate * 100), quantity: qty }))),
      tax: documents.flatMap(({ doc }) => doc.taxes).reduce((sum, { tax_amount: amount }) => sum + Math.round(amount * 100), 0),
      texts: [...notes, ...documents.map(({ doc }) => doc.remarks ?? "")],
    };
  }

  const tell = (name, content) =>
    ask("method/frappe.desk.form.utils.add_comment", {
      method: "POST",
      json: { reference_doctype: DOCTYPE, reference_name: name, content, comment_email: "", comment_by: "" },
    });

  return { find, held, numbers, tell, told, write };
}

module.exports = { erpnext };
