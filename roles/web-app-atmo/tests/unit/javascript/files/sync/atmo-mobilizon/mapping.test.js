"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { UnmappableError, linkedRecord, translate } = require("../../../../../../files/javascript/sync/atmo-mobilizon/mapping");
const { ADDRESS, APPVIEW, PLACE, TOKEN, link, record, uri } = require("./_world");

const mapped = (changes, key = "r1") => translate(record(changes), uri(key), APPVIEW);

test("an in-person event maps every mapped field", () => {
  const { event, unmapped } = mapped();
  const { description, ...rest } = event;
  assert.deepEqual(rest, {
    title: "Beaver meetup",
    beginsOn: "2026-11-05T17:00:00Z",
    endsOn: "2026-11-05T20:00:00Z",
    status: "CONFIRMED",
    visibility: "PUBLIC",
    draft: false,
    onlineAddress: null,
    physicalAddress: { street: "Damm 1", locality: "Berlin", postalCode: "10115", country: "DE", description: "The lodge", geom: "13.4;52.52" },
  });
  assert.equal(
    description,
    "<p>Bring wood.</p><p>And &lt;snacks&gt;.</p>" +
      `<p><a href="${link("r1")}">${link("r1")}</a></p>` +
      '<p><a href="https://beavers.example.org/meetup">https://beavers.example.org/meetup</a></p>',
  );
  assert.deepEqual(unmapped, ["createdAt"]);
});

test("a virtual event maps the online address and reports the address", () => {
  const { event, unmapped } = mapped({
    mode: `${TOKEN}virtual`,
    locations: [
      { $type: ADDRESS, locality: "Berlin" },
      { $type: `${TOKEN}uri`, uri: "https://meet.example.org/room" },
    ],
  });
  assert.equal(event.onlineAddress, "https://meet.example.org/room");
  assert.equal(event.physicalAddress, null);
  assert.ok(unmapped.includes(`locations[0]:${ADDRESS}`));
});

test("a hybrid event maps both and reports extensions", () => {
  const { event, unmapped } = mapped({
    mode: `${TOKEN}hybrid`,
    rsvpExpected: true,
    additionalData: { x: 1 },
    locations: [
      { $type: `${TOKEN}uri`, uri: "https://meet.example.org/room" },
      { $type: ADDRESS, locality: "Berlin" },
      { $type: "community.lexicon.location.hthree", value: "8a1fb46622dffff" },
    ],
  });
  assert.equal(event.onlineAddress, "https://meet.example.org/room");
  assert.deepEqual(event.physicalAddress, { locality: "Berlin" });
  assert.deepEqual(unmapped, ["additionalData", "createdAt", "rsvpExpected", "locations[2]:community.lexicon.location.hthree"]);
});

test("a missing status and a missing mode take the defaults of the lexicon", () => {
  const { event } = mapped({ status: undefined, mode: undefined });
  assert.equal(event.status, "CONFIRMED");
  assert.notEqual(event.physicalAddress, null);
});

test("every status of the lexicon has one in Mobilizon", () => {
  const expected = { scheduled: "CONFIRMED", rescheduled: "CONFIRMED", planned: "TENTATIVE", postponed: "TENTATIVE", cancelled: "CANCELLED" };
  for (const [name, status] of Object.entries(expected)) {
    assert.equal(mapped({ status: `${TOKEN}${name}` }).event.status, status, name);
  }
});

test("a record that cannot be translated is refused", () => {
  const cases = {
    "no name": { name: " " },
    "no start": { startsAt: null },
    "start without an offset": { startsAt: "2026-11-05T18:00:00" },
    "garbled start": { startsAt: "soon" },
    "a day that does not exist": { startsAt: "2026-02-30T18:00:00Z" },
    "an hour that does not exist": { startsAt: "2026-11-05T25:00:00Z" },
    "end before start": { endsAt: "2026-11-05T10:00:00Z" },
    "unknown status": { status: `${TOKEN}maybe` },
    "status without its prefix": { status: "CONFIRMED" },
    "unknown mode": { mode: `${TOKEN}metaverse` },
    "bad coordinates": { locations: [{ $type: PLACE, latitude: "n", longitude: "e" }] },
  };
  for (const [label, changes] of Object.entries(cases)) {
    assert.throws(() => mapped(changes), UnmappableError, label);
  }
  assert.throws(() => translate(["no", "object"], uri("r1"), APPVIEW), UnmappableError);
});

test("an address that is no at:// one is refused", () => {
  assert.throws(() => translate(record(), "https://example.org/not-an-at-uri", APPVIEW), UnmappableError);
});

test("a wrong shape in an optional field does not stop the event", () => {
  const { event } = mapped({ locations: "Berlin", uris: { uri: "https://x.example.org" }, description: null });
  assert.equal(event.physicalAddress, null);
  assert.equal(event.description, `<p><a href="${link("r1")}">${link("r1")}</a></p>`);
});

test("the record behind an event is read from the rules' own link, never from a link of the text", () => {
  const other = link("other", "did:plc:other");
  const { event } = mapped({ description: `Like ${other}`, uris: [{ uri: other }] });
  const linked = `<p>Like <a href="${other}" target="_blank" rel="noopener noreferrer ugc">${other}</a></p>`;
  assert.equal(linkedRecord(event.description.replace(`<p>Like ${other}</p>`, linked)), link("r1"));
  assert.equal(linkedRecord(linked), null);
  assert.equal(linkedRecord(null), null);
});
