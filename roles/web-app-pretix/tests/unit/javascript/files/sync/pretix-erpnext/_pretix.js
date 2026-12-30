"use strict";

const PAGE = 2;
const ITEMS = [
  { id: 1, name: { en: "Ticket", de: "Karte" }, variations: [] },
  { id: 2, name: { en: "Book", de: "Buch" }, variations: [] },
  { id: 3, name: { de: "Essen" }, variations: [{ id: 31, value: { en: "Vegan" } }] },
  { id: 4, name: { en: "Free entry" }, variations: [] },
];
const PRICES = {
  ticket: { item: 1, variation: null, price: "23.00", tax_rate: "19.00", tax_value: "3.67" },
  book: { item: 2, variation: null, price: "10.70", tax_rate: "7.00", tax_value: "0.70" },
  meal: { item: 3, variation: 31, price: "11.90", tax_rate: "19.00", tax_value: "1.90" },
  free: { item: 4, variation: null, price: "0.00", tax_rate: "0.00", tax_value: "0.00" },
  concert: { item: 5, variation: null, price: "20.00", tax_rate: "0.00", tax_value: "0.00" },
};
const ORDERINGS = ["datetime", "code", "status", "last_modified", "cancellation_date"];
const PRIVATE = { attendee_name: "Secret Person", secret: "ticket-secret" };

/** @returns {object} the fields a request names with `include`, as Pretix cuts its answers */
function cut(row, fields) {
  const own = Object.entries(Object.groupBy(fields, (field) => field.split(".")[0]));
  return Object.fromEntries(
    own.map(([name, paths]) => {
      const inner = paths.map((path) => path.split(".")[1]);
      return [name, Array.isArray(row[name]) ? row[name].map((entry) => Object.fromEntries(inner.map((key) => [key, entry[key]]))) : row[name]];
    }),
  );
}

class Pretix {
  /**
   * @param {() => Date} now
   * @param {{token: string, organizer: string}} account
   */
  constructor(now, account) {
    Object.assign(this, { now, account, orders: [], currency: "EUR", between: () => {} });
  }

  #touch(order, values) {
    return Object.assign(order, values, { last_modified: this.now().toISOString() });
  }

  /** @returns {object} an order nobody paid */
  open(code, products, values = {}) {
    const positions = products.map((name) => ({ ...PRICES[name], ...PRIVATE }));
    const order = { code, event: "summer", datetime: this.now().toISOString(), status: "n", email: "buyer@example.org", positions, fees: [], payments: [], refunds: [], testmode: false };
    this.orders.push(this.#touch(order, values));
    return order;
  }

  pay(order) {
    const payments = [...order.payments, { state: "confirmed", payment_date: this.now().toISOString() }];
    return this.#touch(order, { status: "p", payments });
  }

  /** @returns {object} a paid order */
  sell(code, products, values) {
    return this.pay(this.open(code, products, values));
  }

  drop(order, count = 1) {
    return this.#touch(order, { positions: order.positions.slice(0, -count) });
  }

  add(order, product) {
    return this.#touch(order, { positions: [...order.positions, { ...PRICES[product], ...PRIVATE }] });
  }

  refund(order, amount, state = "done") {
    return this.#touch(order, { refunds: [...order.refunds, { state, amount }] });
  }

  /** Cancels an order; with a fee Pretix keeps it as a paid order that holds only the fee. */
  cancel(order, fee) {
    if (!fee) {
      return this.#touch(order, { status: "c" });
    }
    return this.#touch(order, { positions: [], fees: [{ fee_type: "cancellation", description: "", ...fee }] });
  }

  answer({ headers, path, query }) {
    if (headers.Authorization !== `Token ${this.account.token}`) {
      return { status: 401 };
    }
    const base = `/api/v1/organizers/${this.account.organizer}/`;
    const what = path.startsWith(base) ? path.slice(base.length) : "";
    const page = Number(query.get("page") ?? 1);
    const paged = (rows) => ({
      status: 200,
      headers: { "x-page-generated": this.now().toISOString() },
      json: { results: rows.slice((page - 1) * PAGE, page * PAGE), next: rows.length > page * PAGE ? "https://elsewhere.example/next" : null },
    });
    if (what === "orders/") {
      const since = Date.parse(query.get("modified_since"));
      const by = ORDERINGS.includes(query.get("ordering")) ? query.get("ordering") : "datetime";
      const rows = this.orders
        .filter((order) => String(order.testmode) === query.get("testmode") && Date.parse(order.last_modified) >= since)
        .toSorted((one, two) => one[by].localeCompare(two[by]));
      const answer = paged(structuredClone(rows.map((order) => cut(order, query.getAll("include")))));
      this.between(page);
      return answer;
    }
    if (what === "events/summer/") {
      return { status: 200, headers: {}, json: { name: { en: "Summer party" }, currency: this.currency } };
    }
    return what === "events/summer/items/" ? paged(ITEMS) : { status: 404 };
  }
}

module.exports = { Pretix };
