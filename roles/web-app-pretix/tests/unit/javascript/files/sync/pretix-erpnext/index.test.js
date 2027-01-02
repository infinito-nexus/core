"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");

const { SETTINGS, world } = require("./_world");

const POST = "POST";
const writesInvoice = ({ method, path }) => method === POST && path.endsWith("/Sales%20Invoice");
const writesNote = ({ method, path }) => method === POST && path.endsWith(".add_comment");
const totals = (documents) => documents.map(({ pretix_order: number, grand_total: total, docstatus }) => [number, total, docstatus]);

async function booked(products) {
  const both = world();
  const order = both.shop.sell("AAAAA", products);
  await both.run();
  const [invoice] = both.books.invoices;
  both.books.book(invoice);
  return { both, order, invoice };
}

test("a paid order becomes one draft with its lines, its tax and its number", async () => {
  const both = world();
  both.shop.sell("AAAAA", ["ticket", "ticket", "book", "free"]);

  assert.deepEqual((await both.plan()).map(({ text }) => text), ["Write a draft of an invoice for the order SUMMER-AAAAA"]);
  await both.settle();

  const [draft, ...more] = both.books.invoices;
  assert.deepEqual(more, []);
  assert.deepEqual(totals([draft]), [["SUMMER-AAAAA", 56.7, 0]]);
  assert.deepEqual(
    draft.items.map(({ item_name: name, description, qty, rate }) => [name, description, qty, rate]),
    [
      ["Ticket", "Summer party: Ticket", 2, 19.33],
      ["Book", "Summer party: Book", 1, 10],
    ],
  );
  assert.deepEqual(
    draft.taxes.map(({ account_head: head, tax_amount: tax }) => [head, tax]),
    [
      ["VAT 19% - CL", 7.34],
      ["VAT 7% - CL", 0.7],
    ],
  );
  assert.equal(draft.remarks, "Order SUMMER-AAAAA in Pretix: https://tickets.example/control/event/club/summer/orders/AAAAA/");
});

test("an open, a free, a cancelled and a test order make no draft", async () => {
  const both = world();
  both.shop.open("OPEN1", ["ticket"]);
  both.shop.sell("FREE1", ["free"]);
  both.shop.cancel(both.shop.sell("GONE1", ["ticket"]));
  both.shop.sell("TEST1", ["ticket"], { testmode: true });

  assert.deepEqual(await both.plan(), []);
});

test("an order whose first money came before the first day stays out, also when it changes later", async () => {
  const both = world({ since: "2026-01-02" });
  const early = both.shop.sell("EARLY", ["ticket"]);
  await both.settle();
  await both.later(() => both.shop.pay(both.shop.add(early, "ticket")), 2 * 24 * 60);
  both.shop.sell("LATER", ["ticket"]);
  await both.settle();

  assert.deepEqual(totals(both.books.invoices), [["SUMMER-LATER", 23, 0]]);
});

test("a change before the booking becomes one note on the draft", async () => {
  const both = world();
  const order = both.shop.sell("AAAAA", ["ticket", "book"]);
  await both.settle();
  both.later(() => both.shop.refund(both.shop.drop(order), "10.70"));
  assert.deepEqual((await both.plan()).map(({ text }) => text), ["Carry a change of the order SUMMER-AAAAA over to its invoice"]);
  await both.settle();

  const [draft, ...more] = both.books.invoices;
  assert.deepEqual(more, []);
  assert.deepEqual(both.books.notesOf(draft), [
    "SUMMER-AAAAA/2: The order has changed in Pretix. Taken away: 1 × Book at 10.70 EUR. Refunded so far: 10.70 EUR. " +
      "https://tickets.example/control/event/club/summer/orders/AAAAA/",
  ]);
});

test("a cancelled order whose invoice is booked becomes a draft of a credit note", async () => {
  const { both, order, invoice } = await booked(["ticket", "book"]);
  both.later(() => both.shop.cancel(order));
  await both.settle();

  const credit = both.books.invoices.at(-1);
  assert.deepEqual(totals(both.books.invoices), [
    ["SUMMER-AAAAA", 33.7, 1],
    ["SUMMER-AAAAA/2", -33.7, 0],
  ]);
  assert.deepEqual([credit.is_return, credit.return_against], [1, invoice.name]);
  assert.match(credit.remarks, /The order is now cancelled\./);
  assert.deepEqual(both.books.notes, []);
});

test("every later change gets a credit note of its own", async () => {
  const { both, order } = await booked(["ticket", "ticket", "book"]);
  both.later(() => both.shop.drop(order));
  await both.settle();
  both.later(() => both.shop.drop(order));
  await both.settle();

  assert.deepEqual(totals(both.books.invoices).slice(1), [
    ["SUMMER-AAAAA/2", -10.7, 0],
    ["SUMMER-AAAAA/3", -23, 0],
  ]);
});

test("a fee that stays after a cancellation is named and not part of the credit note", async () => {
  const { both, order } = await booked(["ticket"]);
  both.later(() => both.shop.cancel(order, { value: "5.00", tax_rate: "19.00", tax_value: "0.80" }));
  await both.settle();

  const credit = both.books.invoices.at(-1);
  assert.equal(credit.grand_total, -23);
  assert.match(credit.remarks, /Added: 1 × Fee \(cancellation\) at 5\.00 EUR\..*This credit note leaves out what was added\.$/);
});

test("more tickets or only a refund become a note on a booked invoice", async () => {
  const { both, order, invoice } = await booked(["ticket"]);
  both.later(() => both.shop.add(order, "book"));
  await both.settle();
  both.later(() => both.shop.refund(order, "5.00"));
  await both.settle();

  assert.equal(both.books.invoices.length, 1);
  const [more, refund] = both.books.notesOf(invoice);
  assert.match(more, /^SUMMER-AAAAA\/2: .*Added: 1 × Book at 10\.70 EUR\./);
  assert.match(refund, /^SUMMER-AAAAA\/3: .*Refunded so far: 5\.00 EUR\./);
});

test("a refund that is not done yet says nothing", async () => {
  const { both, order } = await booked(["ticket"]);
  both.later(() => both.shop.refund(order, "5.00", "transit"));

  assert.deepEqual(await both.plan(), []);
});

test("a change finds the invoice a person put in the place of a cancelled one", async () => {
  const { both, order, invoice } = await booked(["ticket"]);
  const next = both.books.amend(invoice);
  both.later(() => both.shop.cancel(order));
  await both.settle();

  assert.equal(both.books.notesOf(next).length, 1);
  assert.deepEqual(both.books.notesOf(invoice), []);
});

test("a draft a person deleted is not written again, and a change of its order is reported once", async () => {
  const both = world();
  const order = both.shop.sell("AAAAA", ["ticket"]);
  await both.settle();
  both.books.remove(both.books.invoices[0]);
  both.later(() => both.shop.refund(order, "5.00"));
  await assert.rejects(both.run(), { message: "The order SUMMER-AAAAA changed, but its invoice is gone from ERPNext", transient: false });
  await both.settle();

  assert.deepEqual(both.books.invoices, []);
});

test("a credit note names a change that was only noted on the draft before", async () => {
  const both = world();
  const order = both.shop.sell("AAAAA", ["ticket", "ticket", "ticket"]);
  await both.settle();
  both.later(() => both.shop.drop(order));
  await both.settle();
  both.books.book(both.books.invoices[0]);
  both.later(() => both.shop.cancel(order));
  await both.settle();

  assert.deepEqual(totals(both.books.invoices).at(-1), ["SUMMER-AAAAA/3", -46, 0]);
  const { remarks } = both.books.invoices.at(-1);
  assert.match(remarks, /Taken away: 2 × Ticket.*Earlier changes were only noted on the invoice, so check whether it holds them\. Taken away: 1 × Ticket at 23\.00 EUR\.$/);
});

test("a credit note after another one says nothing about earlier changes", async () => {
  const { both, order } = await booked(["ticket", "book"]);
  both.later(() => both.shop.drop(order));
  await both.settle();
  both.later(() => both.shop.cancel(order));
  await both.settle();

  assert.equal(both.books.invoices.length, 3);
  both.books.invoices.slice(1).forEach(({ remarks }) => assert.doesNotMatch(remarks, /only noted/));
});

test("a run that breaks off after the write makes no second draft, credit note or note", async () => {
  const both = world();
  const order = both.shop.sell("AAAAA", ["ticket", "book"]);
  const save = both.state.savePair;
  const breakOff = async (writes) => {
    both.state.savePair = async (...pair) => {
      if (both.calls.some(writes)) {
        throw new Error("the engine stopped");
      }
      return save(...pair);
    };
    both.calls.length = 0;
    await assert.rejects(both.run(), { message: "the engine stopped" });
    both.state.savePair = save;
    await both.settle();
  };

  await breakOff(writesInvoice);
  assert.deepEqual(totals(both.books.invoices), [["SUMMER-AAAAA", 33.7, 0]]);

  both.later(() => both.shop.refund(order, "5.00"));
  await breakOff(writesNote);
  assert.equal(both.books.notes.length, 1);

  both.books.book(both.books.invoices[0]);
  both.later(() => both.shop.drop(order));
  await breakOff(writesInvoice);
  assert.deepEqual(totals(both.books.invoices).slice(1), [["SUMMER-AAAAA/3", -10.7, 0]]);
});

test("a change that comes while a write is unfinished is carried over after it", async () => {
  const { both, order } = await booked(["ticket", "ticket", "book"]);
  both.later(() => both.shop.drop(order));
  const save = both.state.savePair;
  both.state.savePair = async (kind, pair) => {
    if (pair.known.step === 2) {
      throw new Error("the engine stopped");
    }
    return save(kind, pair);
  };
  await assert.rejects(both.run());
  both.state.savePair = save;
  both.later(() => both.shop.drop(order));
  await both.settle();

  assert.deepEqual(totals(both.books.invoices).slice(1), [
    ["SUMMER-AAAAA/2", -10.7, 0],
    ["SUMMER-AAAAA/3", -23, 0],
  ]);
});

test("an order that is cancelled before its draft could be written leaves nothing behind", async () => {
  const both = world();
  const order = both.shop.sell("AAAAA", ["ticket"]);
  both.failing = writesInvoice;
  await assert.rejects(both.run());
  both.failing = () => false;
  both.later(() => both.shop.cancel(order));
  await both.settle();

  assert.deepEqual(both.books.invoices, []);
  assert.deepEqual(await both.state.pairs("order"), []);
});

/** @returns {object} the same applications with an engine that remembers nothing */
function forgotten({ apps, shop, books, minutes }) {
  return Object.assign(world(), { apps, shop, books, minutes });
}

test("an engine that lost its state joins the drafts that exist", async () => {
  const first = world();
  first.shop.sell("AAAAA", ["ticket"]);
  await first.settle();
  const second = forgotten(first);
  await second.settle();

  assert.equal(first.books.invoices.length, 1);
  assert.deepEqual(first.books.notes, []);
});

for (const state of ["a draft", "booked"]) {
  test(`a change nobody carried over before the state was lost becomes a note when the invoice is ${state}`, async () => {
    const both = world();
    const order = both.shop.sell("AAAAA", ["ticket", "ticket", "book"]);
    await both.settle();
    const [invoice] = both.books.invoices;
    invoice.docstatus = state === "booked" ? 1 : 0;
    both.later(() => both.shop.refund(both.shop.drop(order), "10.70"));
    const second = forgotten(both);
    await second.settle();

    assert.equal(both.books.invoices.length, 1);
    const [note, ...more] = both.books.notesOf(invoice);
    assert.deepEqual(more, []);
    assert.match(note, /^SUMMER-AAAAA\/2: .*Taken away: 1 × Book \(net\) at 10\.00 EUR\. Refunded so far: 10\.70 EUR\. .*lost its memory/);

    second.later(() => {}, 60);
    assert.deepEqual(await second.plan(), []);
  });
}

test("an order cancelled before the state was lost is compared with its invoice too", async () => {
  const { both, order, invoice } = await booked(["ticket"]);
  both.later(() => both.shop.cancel(order));
  const second = forgotten(both);
  assert.deepEqual((await second.plan()).map(({ text }) => text), ["Compare the order SUMMER-AAAAA with its invoice"]);
  await second.settle();

  assert.equal(both.books.invoices.length, 1);
  assert.match(both.books.notesOf(invoice).join("\n"), /^SUMMER-AAAAA\/2: .*Taken away: 1 × Ticket \(net\) at 19\.33 EUR\. The order is now cancelled\./);
});

test("an engine that lost its state counts on after what it wrote, and says nothing twice", async () => {
  const { both, order, invoice } = await booked(["ticket", "ticket", "book"]);
  both.later(() => both.shop.drop(order));
  await both.settle();
  both.later(() => both.shop.refund(order, "5.00"));
  await both.settle();
  const second = forgotten(both);
  await second.settle();
  assert.deepEqual([both.books.invoices.length, both.books.notes.length], [2, 1]);

  second.later(() => second.shop.drop(order));
  await second.settle();
  assert.deepEqual(totals(both.books.invoices).slice(1), [
    ["SUMMER-AAAAA/2", -10.7, 0],
    ["SUMMER-AAAAA/4", -23, 0],
  ]);
  assert.equal(both.books.notesOf(invoice).length, 1);
});

test("a product with another name is no difference after the state was lost, also when a credit note has the new name", async () => {
  const { both, order } = await booked(["ticket", "ticket", "ticket"]);
  both.shop.sell("BBBBB", ["ticket", "book"]);
  await both.settle();
  both.settings.pretix.language = "de";
  both.later(() => both.shop.drop(order));
  await both.settle();
  both.later(() => both.shop.drop(order));
  await both.settle();
  const second = forgotten(both);
  second.settings.pretix.language = "de";
  await second.settle();

  assert.deepEqual(both.books.of("SUMMER-AAAAA").map(({ items }) => items.map(({ item_name: name, qty }) => [name, qty])), [[["Ticket", 3]], [["Ticket", -1]], [["Karte", -1]]]);
  assert.deepEqual(both.books.notes, []);
});

test("a product with the same net price and another tax is a difference after the state was lost", async () => {
  const { both, order, invoice } = await booked(["book"]);
  both.later(() => both.shop.add(both.shop.drop(order), "meal"));
  const second = forgotten(both);
  await second.settle();

  assert.equal(both.books.invoices.length, 1);
  assert.match(both.books.notesOf(invoice).join("\n"), /^SUMMER-AAAAA\/2: The order has changed in Pretix\. Taken away: 1 × Book \(net\) at 10\.00 EUR\. Added: 1 × .+ at 11\.90 EUR\. The sync had lost/);
});

test("orders that need no invoice cost one question to ERPNext for each event, however many they are", async () => {
  const both = world({ dry_run: true });
  Array.from({ length: 12 }, (_, index) => both.shop.sell(`FREE${index}`, ["free"]));
  both.calls.length = 0;
  assert.deepEqual(await both.plan(), []);
  assert.equal(both.calls.filter(({ app }) => app === both.books).length, 1);
});

test("a run that breaks off after the note about a lost state says it once", async () => {
  const both = world();
  const order = both.shop.sell("AAAAA", ["ticket", "book"]);
  await both.settle();
  both.later(() => both.shop.drop(order));
  const second = forgotten(both);
  const save = second.state.savePair;
  second.state.savePair = async (...pair) => {
    if (both.books.notes.length > 0) {
      throw new Error("the engine stopped");
    }
    return save(...pair);
  };
  await assert.rejects(second.run(), { message: "the engine stopped" });
  second.state.savePair = save;
  await second.settle();

  assert.equal(both.books.notes.length, 1);
});

test("an order that could not be written is read again, however long it takes", async () => {
  const both = world();
  const stuck = both.shop.sell("STUCK", ["ticket"]);
  await both.later(() => both.shop.sell("LATER", ["ticket"]), 60);
  const entries = await both.rules.read(both.context);
  await both.rules.settle(new Map([["order SUMMER-STUCK", "kept"], ["order SUMMER-LATER", "done"]]), both.context);
  assert.equal(entries.length, 2);
  assert.equal(await both.state.get("cursor"), stuck.last_modified);

  both.later(() => {}, 60);
  assert.deepEqual((await both.rules.read(both.context)).map(({ number }) => number), ["SUMMER-STUCK", "SUMMER-LATER"]);
});

test("an order that could not be written gets its next try on the next day, also when nobody touches it", async () => {
  const both = world();
  both.shop.sell("STUCK", ["ticket"]);
  const revision = async () => (await both.plan())[0].revision;
  const first = await revision();

  assert.equal(await both.later(revision, 60), first);
  assert.notEqual(await both.later(revision, 24 * 60), first);
});

test("the next run looks only at what changed since", async () => {
  const both = world();
  both.shop.sell("AAAAA", ["ticket"]);
  await both.settle();
  await both.later(() => both.run(), 60);
  both.calls.length = 0;
  both.shop.sell("BBBBB", ["ticket"]);
  await both.settle();

  const [{ query }] = both.calls;
  assert.equal(query.get("modified_since"), "2026-01-01T00:55:00.000Z");
  assert.equal(both.books.invoices.length, 2);
});

test("an earlier first day brings in the orders that were paid before the last run", async () => {
  const both = world({ since: "2026-01-03" });
  both.shop.sell("EARLY", ["ticket"]);
  await both.settle();
  await both.later(() => both.settle(), 4 * 24 * 60);
  assert.deepEqual(both.books.invoices, []);

  both.settings.since = "2026-01-01";
  await both.settle();
  assert.deepEqual(totals(both.books.invoices), [["SUMMER-EARLY", 23, 0]]);
});

test("another organizer brings in its orders from the first day on", async () => {
  const both = world();
  both.shop.sell("AAAAA", ["ticket"]);
  const ofTheatre = both.shop.orders.splice(0);
  await both.settle();
  await both.later(() => both.settle(), 60);

  both.shop.orders = ofTheatre;
  both.settings.pretix.organizer = "theatre";
  await both.settle();
  assert.deepEqual(totals(both.books.invoices), [["SUMMER-AAAAA", 23, 0]]);
});

test("a later first day leaves out no change of an order that is in the books", async () => {
  const { both, order } = await booked(["ticket", "book"]);
  await both.later(() => both.settle(), 60);
  await both.later(() => both.shop.drop(order), 60);

  both.settings.since = "2026-02-01";
  await both.settle();
  assert.equal(both.books.invoices.length, 2);
});

test("a product with another name changes nothing", async () => {
  const { both, order } = await booked(["ticket"]);
  both.settings.pretix.language = "de";
  both.later(() => both.shop.refund(order, "0.00", "created"));

  assert.deepEqual(await both.plan(), []);
});

test("a missing or senseless setting is named", () => {
  const { rules } = world();
  const wrong = (changes) => () => rules.check({ ...structuredClone(SETTINGS), ...changes });
  const books = SETTINGS.erpnext;

  assert.doesNotThrow(wrong({}));
  assert.throws(wrong({ erpnext: { ...books, customer: "" } }), { message: "Missing settings: erpnext.customer" });
  assert.throws(wrong({ since: "" }), { message: /first day/ });
  assert.throws(wrong({ since: "soon" }), { message: /first day/ });
  assert.throws(wrong({ since: "2026-13-01" }), { message: /first day/ });
  assert.throws(wrong({ erpnext: { ...books, taxes: [] } }), { message: /taxes/ });
  assert.throws(wrong({ erpnext: { ...books, taxes: [{ rate: 19 }] } }), { message: /taxes/ });
});
