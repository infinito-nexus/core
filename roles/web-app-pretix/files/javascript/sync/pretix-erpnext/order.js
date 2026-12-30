"use strict";

const CANCELLED = "c";
const STATUS = { n: "unpaid", p: "paid", e: "expired", c: "cancelled" };
const RECEIVED = ["confirmed", "refunded"];

const cents = (value) => Math.round(Number(value) * 100);
const money = (value, currency) => `${(value / 100).toFixed(2)} ${currency}`;

function line(kind, name, price, { tax_rate: rate, tax_value: tax }) {
  const gross = cents(price);
  const entry = { name, gross, tax: cents(tax), rate: Number(rate) };
  return { ...entry, key: [kind, gross, entry.tax, entry.rate].join(" ") };
}

/**
 * @param {object} order as Pretix answers it
 * @param {(item: number, variation: number|null) => string} named
 * @returns {{status: string, refunded: number, lines: object[]}} what counts for the books, in cents; equal lines are
 *   one with a quantity, and its key stays the same when a product gets another name
 */
function view(order, named) {
  const sold = [
    ...order.positions.map((entry) => line(`${entry.item}/${entry.variation ?? ""}`, named(entry.item, entry.variation), entry.price, entry)),
    ...order.fees.map((entry) => line(`${entry.fee_type}/${entry.description}`, entry.description || `Fee (${entry.fee_type})`, entry.value, entry)),
  ];
  const charged = order.status === CANCELLED ? [] : sold.filter(({ gross }) => gross !== 0);
  const refunds = order.refunds.filter(({ state }) => state === "done").map(({ amount }) => cents(amount));
  return {
    status: order.status,
    refunded: refunds.reduce((sum, amount) => sum + amount, 0),
    lines: [...Map.groupBy(charged, ({ key }) => key).values()].map((same) => ({ ...same[0], quantity: same.length })),
  };
}

/** @returns {string} the day the first money of an order came in, empty while none did */
const firstPaid = ({ payments }) =>
  payments
    .filter(({ state, payment_date: date }) => RECEIVED.includes(state) && date)
    .map(({ payment_date: date }) => date.slice(0, 10))
    .sort()[0] ?? "";

/** @returns {object[]} the lines of the one without those of the other */
function less(from, to) {
  const kept = new Map(to.map(({ key, quantity }) => [key, quantity]));
  return from.map((entry) => ({ ...entry, quantity: entry.quantity - (kept.get(entry.key) ?? 0) })).filter(({ quantity }) => quantity > 0);
}

/** @returns {{gone: object[], added: object[]}} the lines one view holds more or fewer of than the other */
const difference = (before, after) => ({ gone: less(before.lines, after.lines), added: less(after.lines, before.lines) });

function differs(before, after) {
  const { gone, added } = difference(before, after);
  return gone.length + added.length > 0 || before.status !== after.status || before.refunded !== after.refunded;
}

function moves({ gone, added }, currency) {
  const list = (lines) => lines.map(({ quantity, name, gross }) => `${quantity} × ${name} at ${money(gross, currency)}`).join(", ");
  return [gone.length > 0 && `Taken away: ${list(gone)}.`, added.length > 0 && `Added: ${list(added)}.`].filter(Boolean);
}

/**
 * @param {{lines: object[], written: object[]}} last written: the lines the documents of the sync hold
 * @param {string} currency
 * @returns {string} what a person was told in a note and no document of the sync holds; empty when there is nothing
 */
function noted({ lines, written }, currency) {
  const open = moves(difference({ lines: written }, { lines }), currency);
  return open.length > 0 ? `Earlier changes were only noted on the invoice, so check whether it holds them. ${open.join(" ")}` : "";
}

/**
 * @param {string} mark the number of the order and of this change
 * @param {object} before
 * @param {object} after
 * @param {string} currency
 * @returns {string} what changed, for the person who keeps the books
 */
function story(mark, before, after, currency) {
  return [
    `${mark}: The order has changed in Pretix.`,
    ...moves(difference(before, after), currency),
    before.status !== after.status && `The order is now ${STATUS[after.status]}.`,
    before.refunded !== after.refunded && `Refunded so far: ${money(after.refunded, currency)}.`,
  ]
    .filter(Boolean)
    .join(" ");
}

module.exports = { difference, differs, firstPaid, less, noted, story, view };
