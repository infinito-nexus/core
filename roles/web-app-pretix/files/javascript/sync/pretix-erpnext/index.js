"use strict";

const { erpnext } = require("./erpnext");
const { difference, differs, firstPaid, less, noted, story, view } = require("./order");
const { pretix } = require("./pretix");

const KIND = "order";
const CURSOR = "cursor";
const PAID = "p";
const OVERLAP = 5 * 60_000;
const NEEDED = ["pretix.url", "pretix.token", "pretix.organizer", "pretix.language", "erpnext.url", "erpnext.token", "erpnext.company", "erpnext.customer", "erpnext.unit"];
const NOTHING = { step: 0, status: "n", refunded: 0, lines: [], written: [] };

const markOf = (number, step) => (step === 1 ? number : `${number}/${step}`);

module.exports = (helpers) => {
  const { PublicError } = helpers;
  let seen;

  function check(settings) {
    const missing = NEEDED.filter((path) => !path.split(".").reduce((value, part) => value?.[part], settings));
    if (missing.length > 0) {
      throw new PublicError(`Missing settings: ${missing.join(", ")}`);
    }
    if (Number.isNaN(Date.parse(settings.since)) || !/^\d{4}-\d{2}-\d{2}$/.test(settings.since)) {
      throw new PublicError("The setting since needs the first day whose orders go into the books, for example 2027-01-01");
    }
    const { taxes } = settings.erpnext;
    if (!taxes?.length || taxes.some(({ rate, account }) => !(Number(rate) > 0) || !account)) {
      throw new PublicError("Every entry of taxes needs a rate and an account");
    }
  }

  /** An order that failed gets a new try every day, because what stops it is mostly mended outside of Pretix. */
  async function read({ settings, state, now: clock }) {
    const today = clock().toISOString().slice(0, 10);
    const source = pretix(helpers, settings.pretix);
    const known = new Map((await state.pairs(KIND)).map((pair) => [pair.left, pair.known]));
    const { orders, at } = await source.orders((await state.get(CURSOR)) ?? `${settings.since}T00:00:00+14:00`);
    const events = new Map();
    for (const slug of new Set(orders.map(({ event }) => event))) {
      events.set(slug, await source.event(slug));
    }
    const entries = orders.map((order) => {
      const number = `${order.event.toUpperCase()}-${order.code}`;
      const { named, ...event } = events.get(order.event);
      const now = view(order, named);
      const wanted = now.status === PAID && now.lines.length > 0 && firstPaid(order) >= settings.since;
      const link = source.linkTo(order.event, order.code);
      const changed = order.last_modified;
      return { key: `order ${number}`, revision: `${changed} ${today}`, changed, number, event, link, now, wanted, known: known.get(number) };
    });
    seen = { at, entries };
    return entries;
  }

  const plan = (entries) =>
    entries.flatMap((entry) => {
      if (!entry.known) {
        return entry.wanted ? [{ ...entry, text: `Write a draft of an invoice for the order ${entry.number}` }] : [];
      }
      const open = entry.known.pending || differs(entry.known, entry.now);
      return open ? [{ ...entry, text: `Carry a change of the order ${entry.number} over to its invoice` }] : [];
    });

  /** Joins what ERPNext holds already, because a run broke off after writing it or the state got lost. */
  async function resume({ pending, ...last }, { number, now }, target) {
    if (last.step > 0 && !pending) {
      return last;
    }
    const invoice = await target.find(number);
    if (last.step === 0) {
      const drafted = pending ?? now;
      return invoice ? { ...drafted, written: drafted.lines, step: 1 } : last;
    }
    const mark = markOf(number, last.step + 1);
    const credit = await target.find(mark);
    const done = credit ?? (invoice && (await target.told(invoice.name, mark)));
    const written = credit ? less(last.written, difference(last, pending).gone) : last.written;
    return done ? { ...pending, written, step: last.step + 1 } : last;
  }

  /** @returns {Promise<object[]|null>} the lines the documents of the sync hold afterwards; null when the invoice is gone */
  async function carry(last, { number, event, link, now }, target) {
    const mark = markOf(number, last.step + 1);
    if (last.step === 0) {
      await target.write({ number, lines: now.lines, event, remarks: `Order ${number} in Pretix: ${link}` });
      return now.lines;
    }
    const invoice = await target.find(number);
    if (!invoice) {
      return null;
    }
    const { gone, added } = difference(last, now);
    const text = `${story(mark, last, now, event.currency)} ${link}`;
    if (!invoice.booked || gone.length === 0) {
      await target.tell(invoice.name, text);
      return last.written;
    }
    const hints = [added.length > 0 && "This credit note leaves out what was added.", noted(last, event.currency)];
    await target.write({ number: mark, lines: gone, event, remarks: [text, ...hints].filter(Boolean).join(" "), against: invoice.name });
    return less(last.written, gone);
  }

  async function apply(entry, { settings, state }) {
    const { number, now, wanted } = entry;
    const target = erpnext(helpers, settings.erpnext);
    const keep = (known) => state.savePair(KIND, { left: number, right: number, known });
    const last = await resume(entry.known ?? NOTHING, entry, target);
    if (last.step === 0 && !wanted) {
      await state.dropPair(KIND, number);
      return;
    }
    if (!differs(last, now)) {
      await keep(last);
      return;
    }
    await keep({ ...last, pending: now });
    const written = await carry(last, entry, target);
    await keep({ ...now, written: written ?? last.written, step: last.step + 1 });
    if (!written) {
      throw Object.assign(new PublicError(`The order ${number} changed, but its invoice is gone from ERPNext`), { transient: false });
    }
  }

  async function settle(results, { state }) {
    const open = seen.entries.filter(({ key }) => results.has(key) && results.get(key) !== "done").map(({ changed }) => changed);
    await state.set(CURSOR, open.sort()[0] ?? new Date(Date.parse(seen.at) - OVERLAP).toISOString());
  }

  return { apply, check, plan, read, settle };
};
