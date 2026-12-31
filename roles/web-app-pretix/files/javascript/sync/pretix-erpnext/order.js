"use strict";

const PAID = "p";
const CANCELLED = "c";
const NAME_LENGTH = 140;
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

const standing = ({ status }) => `The order is now ${STATUS[status]}.`;
const returned = ({ refunded }, currency) => `Refunded so far: ${money(refunded, currency)}.`;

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
    before.status !== after.status && standing(after),
    before.refunded !== after.refunded && returned(after, currency),
  ]
    .filter(Boolean)
    .join(" ");
}

/**
 * @param {object[]} open the lines of the documents; what is taken is no longer open
 * @param {number} wanted
 * @returns {number} how many of the wanted items the lines hold
 */
function take(open, wanted) {
  let missing = wanted;
  for (const entry of open) {
    const quantity = Math.max(0, Math.min(entry.quantity, missing));
    entry.quantity -= quantity;
    missing -= quantity;
  }
  return wanted - missing;
}

/**
 * @param {{items: {name: string, net: number, quantity: number}[], tax: number, texts: string[]}} held what the documents
 *   of the sync hold together, in cents, and what a person was told in them
 * @param {object} now the view of the order
 * @param {string} currency
 * @returns {{status: string, refunded: number, lines: object[]}} the last view the documents agree with; an item with the
 *   same net price and another name is the same one while the tax of all items agrees, and an item that is not in the
 *   order any more has its net price, because a document keeps no tax for one item
 */
function remembered({ items, tax, texts }, now, currency) {
  const said = (text) => texts.some((entry) => entry.includes(text));
  const keyOf = (name, net) => `document ${net} ${name}`;
  const open = new Map();
  for (const { name, net, quantity } of items) {
    const key = keyOf(name, net);
    if (!open.has(key)) {
      open.set(key, { key, name: `${name} (net)`, gross: net, tax: 0, rate: 0, quantity: 0 });
    }
    open.get(key).quantity += quantity;
  }
  const pricedAt = (net) => [...open.values()].filter(({ gross }) => gross === net);
  for (const credit of [...open.values()].filter(({ quantity }) => quantity < 0)) {
    credit.quantity += take(pricedAt(credit.gross), -credit.quantity);
  }
  const taxed = now.lines.reduce((sum, entry) => sum + entry.tax * entry.quantity, 0) === tax;
  const wanted = now.lines.map((entry) => ({ entry, net: entry.gross - entry.tax }));
  const named = wanted.map(({ entry, net }) => {
    const same = open.get(keyOf(entry.name.slice(0, NAME_LENGTH), net));
    return same ? take([same], entry.quantity) : 0;
  });
  const matched = wanted.map(({ entry, net }, index) => {
    return { ...entry, quantity: named[index] + (taxed ? take(pricedAt(net), entry.quantity - named[index]) : 0) };
  });
  return {
    status: said(standing(now)) ? now.status : PAID,
    refunded: said(returned(now, currency)) ? now.refunded : 0,
    lines: [...matched, ...open.values()].filter(({ quantity }) => quantity > 0),
  };
}

module.exports = { NAME_LENGTH, PAID, difference, differs, firstPaid, less, noted, remembered, story, view };
