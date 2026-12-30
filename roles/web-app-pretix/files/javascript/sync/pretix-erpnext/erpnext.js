"use strict";

const DOCTYPE = "Sales Invoice";
const NAME_LENGTH = 140;
const BOOKED = 1;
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

  /** @returns {Promise<{name: string, booked: boolean}|undefined>} the document with this number nobody cancelled */
  async function find(number) {
    const query = new URLSearchParams({
      fields: JSON.stringify(["name", "docstatus"]),
      filters: JSON.stringify([
        ["pretix_order", "=", number],
        ["docstatus", "<", 2],
      ]),
    });
    const [row] = (await ask(`resource/${encodeURIComponent(DOCTYPE)}?${query}`)).data;
    return row && { name: row.name, booked: row.docstatus === BOOKED };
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

  /** @returns {Promise<boolean>} whether a note of the document begins with this mark */
  async function told(name, mark) {
    const query = new URLSearchParams({ doctype: DOCTYPE, name });
    const { docinfo } = await ask(`method/frappe.desk.form.load.getdoc?${query}`);
    return docinfo.comments.some(({ content }) => content.includes(`${mark}: `));
  }

  const tell = (name, content) =>
    ask("method/frappe.desk.form.utils.add_comment", {
      method: "POST",
      json: { reference_doctype: DOCTYPE, reference_name: name, content, comment_email: "", comment_by: "" },
    });

  return { find, tell, told, write };
}

module.exports = { erpnext };
