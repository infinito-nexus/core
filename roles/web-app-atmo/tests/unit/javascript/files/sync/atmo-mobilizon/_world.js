"use strict";

const createRules = require("../../../../../../files/javascript/sync/atmo-mobilizon/index");
const { Engine, PublicError } = require("../../../../../../../../tests/unit/javascript/utils/sync-engine");

const COLLECTION = "community.lexicon.calendar.event";
const TOKEN = `${COLLECTION}#`;
const ADDRESS = "community.lexicon.location.address";
const PLACE = "community.lexicon.location.geo";
const DID = "did:plc:alice";
const OTHER = "did:plc:berta";
const APPVIEW = "https://rsvp.example.org";

const SETTINGS = {
  pds_url: "https://pds.example.org",
  appview_url: APPVIEW,
  mobilizon_url: "https://event.example.org",
  email: "atmo-bridge@example.org",
  password: "pw",
  interval_seconds: 60,
  stale_seconds: 900,
  dry_run: false,
};

const uri = (key, did = DID) => `at://${did}/${COLLECTION}/${key}`;
const link = (key, did = DID) => `${APPVIEW}/p/${did}/e/${key}`;

const record = (changes = {}) => ({
  $type: COLLECTION,
  name: "Beaver meetup",
  description: "Bring wood.\n\nAnd <snacks>.",
  createdAt: "2026-10-01T10:00:00Z",
  startsAt: "2026-11-05T18:00:00+01:00",
  endsAt: "2026-11-05T21:00:00+01:00",
  status: `${TOKEN}scheduled`,
  mode: `${TOKEN}inperson`,
  locations: [
    { $type: ADDRESS, street: "Damm 1", locality: "Berlin", postalCode: "10115", country: "DE", name: "The lodge" },
    { $type: PLACE, latitude: "52.52", longitude: "13.40" },
  ],
  uris: [{ uri: "https://beavers.example.org/meetup" }],
  ...changes,
});

class Pds {
  constructor(pageSize = 2) {
    Object.assign(this, { pageSize, repositories: new Map(), edits: 0 });
  }

  #repository(did) {
    if (!this.repositories.has(did)) {
      this.repositories.set(did, { rev: null, active: true, records: new Map() });
    }
    return this.repositories.get(did);
  }

  #edit(did, work) {
    this.edits += 1;
    const repository = this.#repository(did);
    work(repository.records, `c${this.edits}`);
    repository.rev = `r${this.edits}`;
  }

  put(key, value = record(), did = DID) {
    this.#edit(did, (records, cid) => records.set(key, { uri: uri(key, did), cid, value }));
  }

  remove(key, did = DID) {
    this.#edit(did, (records) => records.delete(key));
  }

  #page(name, items, query) {
    const start = Number(query.get("cursor") ?? 0);
    const end = start + this.pageSize;
    return { status: 200, json: { [name]: items.slice(start, end), ...(end < items.length && { cursor: String(end) }) } };
  }

  answer({ path, query }) {
    if (path === "/xrpc/com.atproto.sync.listRepos") {
      return this.#page("repos", [...this.repositories].map(([did, { rev, active }]) => ({ did, rev, active })), query);
    }
    if (path === "/xrpc/com.atproto.repo.listRecords" && query.get("collection") === COLLECTION) {
      return this.#page("records", [...this.repositories.get(query.get("repo")).records.values()], query);
    }
    return { status: 404 };
  }
}

/** A Mobilizon that speaks German with the bridge, so no rule can lean on the text of an error. */
class Mobilizon {
  constructor() {
    Object.assign(this, { events: new Map(), last: 100, foreign: [] });
  }

  add(event) {
    this.last += 1;
    this.events.set(String(this.last), event);
    return String(this.last);
  }

  #carryOut(query, variables) {
    const [, name] = /\{ (\w+)/.exec(query);
    const { eventId, organizerActorId, page, limit, email, password, ...event } = variables;
    const refuse = (status, message, field = null) => {
      throw { status_code: status, message, field };
    };
    const refuseShort = () => event.title.length < 3 && refuse(422, ["should be at least 3 character(s)"], "title");
    const found = () => this.events.has(eventId) || refuse(500, "Veranstaltung nicht gefunden");
    return {
      login: () => (email === SETTINGS.email && password === SETTINGS.password ? { accessToken: "tok" } : refuse(404, "User nicht gefunden")),
      loggedPerson: () => {
        const all = [...this.events].map(([id, { description }]) => ({ id, description }));
        return { id: "42", organizedEvents: page && { total: all.length, elements: all.slice((page - 1) * limit, page * limit) } };
      },
      createEvent: () => {
        refuseShort();
        return organizerActorId === "42" ? { id: this.add(event) } : refuse(403, "Profil gehört nicht dir");
      },
      updateEvent: () => {
        found();
        refuseShort();
        this.events.set(eventId, event);
        return { id: eventId };
      },
      deleteEvent: () => {
        found();
        this.events.delete(eventId);
        return { id: eventId };
      },
    }[name]();
  }

  answer({ path, headers, json: { query, variables = {} } }) {
    const [, name] = /\{ (\w+)/.exec(query);
    if (path !== "/api" || (name !== "login" && headers.Authorization !== "Bearer tok")) {
      return { status: 401 };
    }
    try {
      return { status: 200, json: { data: { [name]: this.#carryOut(query, variables) } } };
    } catch (error) {
      return { status: 200, json: { data: { [name]: null }, errors: [error] } };
    }
  }
}

class World extends Engine {
  constructor({ settings = {}, state, pds = new Pds(), mobilizon = new Mobilizon() } = {}) {
    super(createRules, { settings: { ...SETTINGS, ...settings }, state });
    Object.assign(this, { pds, mobilizon });
    this.apps = { [SETTINGS.pds_url]: pds, [SETTINGS.mobilizon_url]: mobilizon };
  }

  written() {
    const names = this.calls
      .filter(({ app }) => app === this.mobilizon)
      .map(({ json }) => /\{ (\w+)/.exec(json.query)[1])
      .filter((name) => name.endsWith("Event"));
    this.calls = [];
    return names;
  }

  /** @returns {Promise<object>} the id in Mobilizon and the cid by the address of the record */
  async mirrored() {
    return Object.fromEntries((await this.state.pairs("event")).map(({ left, right, known }) => [left, [right, known.cid]]));
  }

  async revision(did = DID) {
    return (await this.state.pairs("repository")).find(({ left }) => left === did)?.known.rev;
  }

  async tryRun() {
    const results = new Map();
    for (const action of await this.plan()) {
      const outcome = await this.rules.apply(action, this.context).then(() => "done", (error) => (this.fault = error) && "error");
      results.set(action.key, outcome);
    }
    await this.rules.settle(results, this.context);
    return results;
  }
}

module.exports = { ADDRESS, APPVIEW, COLLECTION, DID, Mobilizon, OTHER, PLACE, Pds, PublicError, SETTINGS, TOKEN, World, link, record, uri };
