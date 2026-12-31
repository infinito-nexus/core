"use strict";

const { cpSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } = require("node:fs");
const { tmpdir } = require("node:os");
const { join, resolve } = require("node:path");

const { microblog, status } = require("./_microblog");
const { route, settingsOf } = require("./_posts");

const ROLE = resolve(__dirname, "../../../../../..");
const START = Date.parse("2026-12-29T12:00:00Z");
const OPENPOST = "https://publish.example";
const ACCOUNTS = [
  { id: "acc-x", slug: "x-press", platform: "x" },
  { id: "acc-li", slug: "linkedin-press", platform: "linkedin" },
];

class PublicError extends Error {}

class RefusedError extends PublicError {
  transient = false;
}

const answered = (code, { headers = {}, answer = "" } = {}) =>
  Object.assign(new PublicError(`answered ${code}`), { status: code, transient: code >= 500 || code === 429, refused: code < 500, headers, answer });

const unreachable = () => Object.assign(new PublicError("gave no answer (ECONNREFUSED)"), { status: null, transient: true, refused: true, headers: {} });

function install() {
  const folder = mkdtempSync(join(tmpdir(), "crossposter-rules-"));
  process.once("exit", () => rmSync(folder, { recursive: true, force: true }));
  cpSync(join(ROLE, "files/javascript/sync/crossposter"), folder, { recursive: true });
  cpSync(join(ROLE, "files/sql/sync/crossposter"), join(folder, "sql"), { recursive: true });
  return folder;
}

const installed = install();
const statements = new Map(readdirSync(join(installed, "sql")).map((file) => [readFileSync(join(installed, "sql", file), "utf8"), file.replace(".sql", "")]));

class Database {
  items = [];
  cursors = new Map();
  held = true;
  open = 0;

  async query(text, values) {
    const work = { try_lock: "lock", cursor: "cursor", open_items: "unfinished", advance: "advance", update_item: "update", resend_item: "resend", mark_notified: "notified" };
    return { rows: this[work[statements.get(text)]](...values) ?? [] };
  }

  async end() {
    this.open -= 1;
  }

  row(id) {
    return this.items.find((item) => item.id === id);
  }

  lock() {
    return [{ held: this.held }];
  }

  cursor(name, source) {
    const kept = this.cursors.get(name);
    return kept?.source === source ? [{ cursor: kept.cursor }] : [];
  }

  unfinished(platform) {
    const unfinished = ({ state, notified }) => ["pending", "drafted", "submitted"].includes(state) || (["failed", "dead_lettered"].includes(state) && !notified);
    return this.items.filter((item) => item.payload.platform === platform && unfinished(item)).map((item) => ({ ...item }));
  }

  advance(name, source, cursor, entries) {
    for (const { target, network, payload } of JSON.parse(entries)) {
      if (!this.items.some((item) => item.source_uri === payload.uri && item.target === target)) {
        const place = { id: String(this.items.length + 1), route: name, source_uri: payload.uri, source_url: payload.url, target, network, payload };
        this.items.push({ ...place, state: "pending", publication_id: "", attempts: 0, resends: 0, next_attempt_at: new Date(0), last_error: "", notified: false });
      }
    }
    this.cursors.set(name, { source, cursor });
  }

  update(id, state, publication_id, attempts, last_error, next_attempt_at) {
    Object.assign(this.row(id), { state, publication_id, attempts, last_error, next_attempt_at });
  }

  resend(id, attempts, last_error, next_attempt_at) {
    const row = this.row(id);
    Object.assign(row, { state: "pending", publication_id: "", resends: row.resends + 1, attempts, last_error, next_attempt_at });
  }

  notified(id) {
    this.row(id).notified = true;
  }
}

const publicMedia = (media) => media.map((medium) => ({ ...medium, public_url_checked_at: "now", public_url_ready: true }));
const drafts = (renditions) => renditions.map((rendition) => ({ ...rendition, status: "draft" }));

class Desk {
  accounts = [...ACCOUNTS];
  sets = [];
  publications = new Map();
  keys = [];
  answers = new Map();
  media = [];
  validated = 0;

  async answer(method, path, json, headers, query) {
    const [, id, verb] = /^\/publications\/([^/]+)(?:\/(.+))?$/.exec(path) ?? [];
    if (id && !this.publications.has(id)) {
      throw answered(404);
    }
    const publication = this.publications.get(id);
    if (path === "/accounts" || path === "/social-sets") {
      return path === "/accounts" ? this.accounts : this.sets;
    }
    if (path === "/publications") {
      return method === "GET" ? this.page(query) : this.create(json, headers["Idempotency-Key"]);
    }
    if (path === "/media/upload-session") {
      this.media.push(json);
      const number = this.media.length;
      return { complete_url: `/api/v1/media/upload-session/${number}/complete`, upload: { url: `/media/upload/${number}`, method: "PUT", headers: {} } };
    }
    if (path.endsWith("/complete")) {
      return { id: `media-${this.media.length}` };
    }
    if (json?.expected_revision && !["draft", "scheduled"].includes(publication.status)) {
      throw answered(400);
    }
    if (json?.expected_revision && publication.revision !== json.expected_revision) {
      throw answered(409);
    }
    if (verb === "validate") {
      this.validated += 1;
    } else if (verb === "publish-now") {
      publication.status = "scheduled";
    } else if (method === "PUT") {
      const { expected_revision: revision, segments, renditions, ...fields } = json;
      const media = publicMedia(segments.flatMap((segment) => segment.media));
      Object.assign(publication, fields, { revision: revision + 1, media, renditions: drafts(renditions) });
    }
    return publication;
  }

  page(query) {
    const [offset, limit] = ["offset", "limit"].map((name) => Number(query.get(name)));
    return [...this.publications.values()].reverse().slice(offset, offset + limit);
  }

  /**
   * @param {object} json
   * @param {string} key a known one gives the first answer again, however the publication looks by now, and takes no other input
   */
  create(json, key) {
    const input = JSON.stringify(json);
    const known = this.answers.get(key);
    if (known) {
      if (known.input !== input) {
        throw answered(409, { answer: "idempotency key was already used with a different request" });
      }
      return known.publication;
    }
    this.keys.push(key);
    const publication = { ...json, id: `pub-${this.keys.length}`, revision: 1, status: "draft", renditions: drafts(json.renditions), media: publicMedia(json.media) };
    this.publications.set(publication.id, publication);
    this.answers.set(key, { input, publication: structuredClone(publication) });
    return publication;
  }

  published() {
    return [...this.publications.values()].filter((publication) => publication.status === "scheduled").map(({ id }) => id);
  }

  outcome(...renditions) {
    this.publications.forEach((publication) => Object.assign(publication, { renditions }));
  }
}

class World {
  /**
   * @param {object[]} [routes]
   * @param {object} [changes] of the settings
   */
  constructor(routes = [route()], changes = {}) {
    Object.assign(this, { minutes: 0, calls: [], downloads: [], uploads: [], logged: [], mails: [], mailed: new Set(), failing: () => null });
    this.settings = settingsOf(routes, changes);
    this.database = new Database();
    this.desk = new Desk();
    this.source = microblog([]);
    this.download = () => "picture";
    this.toJpeg = (picture) => `jpeg of ${picture}`;
    this.rules = require(installed)(this.helpers());
  }

  helpers() {
    return {
      PublicError,
      RefusedError,
      connect: async () => {
        this.database.open += 1;
        return this.database;
      },
      delay: (attempts, headers, now, { baseSeconds, capSeconds }) => Math.max(Number(headers["retry-after"] ?? 0), Math.min(capSeconds, baseSeconds * 2 ** (attempts - 1))),
      download: async (url, options) => {
        this.downloads.push({ url, ...options });
        writeFileSync(options.target, this.download(url));
      },
      request: (...call) => this.request(...call),
      sleep: async () => {},
      toJpeg: async (source, target) => writeFileSync(target, this.toJpeg(readFileSync(source, "utf8"))),
      upload: async (url, { source, ...options }) => {
        this.uploads.push({ url, content: readFileSync(source, "utf8"), ...options });
      },
    };
  }

  async request(url, { method = "GET", headers, json }) {
    const { origin, pathname, href, searchParams } = new URL(url);
    this.calls.push({ method, url: href, headers, json });
    const error = this.failing({ method, origin, path: pathname, json });
    if (error) {
      throw error;
    }
    if (origin !== OPENPOST) {
      const { json: found } = await this.source.request(url, { headers });
      if (!found) {
        throw answered(404);
      }
      return { json: structuredClone(found) };
    }
    return { json: structuredClone(await this.desk.answer(method, pathname.replace("/api/v1", ""), json, headers, searchParams)) };
  }

  started() {
    this.source.known.push(status(100));
    this.settings.routes.forEach(({ name, source }) => this.database.cursors.set(name, { source: `${source.platform} ${source.base_url} ${source.account}`, cursor: "100" }));
    return this;
  }

  post(number, changes) {
    this.source.known.push(status(number, changes));
    return this;
  }

  get now() {
    return new Date(START + this.minutes * 60_000);
  }

  get context() {
    return { settings: this.settings, now: () => this.now, log: (line) => this.logged.push(line) };
  }

  /**
   * One run. An item that fails for good is mailed once.
   * @returns {Promise<Record<string, string>>} how each action went
   */
  async run() {
    const { context, rules } = this;
    const outcomes = new Map();
    try {
      for (const action of rules.plan(await rules.read(context), this.settings)) {
        outcomes.set(action.key, action.waiting ? "waiting" : await this.attempt(action, context));
      }
      await rules.settle(outcomes, context);
    } finally {
      await rules.release(context);
    }
    return Object.fromEntries(outcomes);
  }

  async attempt(action, context) {
    const item = `${action.key} ${action.revision}`;
    if (this.mailed.has(item)) {
      return "mailed";
    }
    try {
      await this.rules.apply(action, context);
      return "done";
    } catch (error) {
      if (error.transient === false) {
        this.mailed.add(item);
        this.mails.push(error);
      }
      return error.message;
    }
  }

  async runs(count) {
    const outcomes = [];
    for (let run = 0; run < count; run += 1) {
      outcomes.push(await this.run());
      this.minutes += 60;
    }
    return outcomes;
  }

  states() {
    return this.database.items.map(({ state }) => state);
  }
}

module.exports = { ACCOUNTS, OPENPOST, PublicError, RefusedError, World, answered, installed, unreachable };
