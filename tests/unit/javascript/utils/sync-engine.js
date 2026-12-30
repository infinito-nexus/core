"use strict";

const { createHmac } = require("node:crypto");

const START = Date.parse("2026-01-01T00:00:00Z");

class PublicError extends Error {}

function memoryState() {
  const values = new Map();
  const pairs = {};
  const of = (kind) => (pairs[kind] ??= new Map());
  return {
    get: async (name) => structuredClone(values.get(name) ?? null),
    set: async (name, value) => void values.set(name, structuredClone(value)),
    pairs: async (kind) => [...of(kind).values()].map((pair) => structuredClone(pair)),
    savePair: async (kind, pair) => {
      if ([...of(kind).values()].some(({ left, right }) => left !== pair.left && right === pair.right)) {
        throw new Error(`${kind} ${pair.right} belongs to another pair`);
      }
      of(kind).set(pair.left, structuredClone(pair));
    },
    dropPair: async (kind, left) => void of(kind).delete(left),
  };
}

const signed = ({ algorithm, secret, body, signature }) => createHmac(algorithm, secret).update(body).digest("hex") === signature;

class Engine {
  /**
   * @param {Function} createRules what the entry file of the sync exports
   * @param {object} options
   * @param {object} options.settings
   * @param {object} [options.state]
   */
  constructor(createRules, { settings, state = memoryState() }) {
    Object.assign(this, { minutes: 0, calls: [], apps: {}, logged: [], failing: () => false, settings, state });
    this.helpers = { PublicError, request: (...call) => this.#request(...call), signed };
    this.rules = createRules(this.helpers);
  }

  get now() {
    return new Date(START + this.minutes * 60_000);
  }

  async #request(url, { method = "GET", headers = {}, json, body, forward = false, secretPath = false, timeoutSeconds } = {}) {
    const { origin, pathname, searchParams } = new URL(url);
    const sent = json && JSON.parse(JSON.stringify(json));
    const call = { app: this.apps[origin], method, path: pathname, query: searchParams, headers, json: sent, body, forward, timeoutSeconds };
    this.calls.push(call);
    const answer = this.failing(call) ? { status: 502 } : await call.app.answer(call);
    if (answer.status >= 300) {
      const { status } = answer;
      const address = secretPath ? origin : `${origin}${pathname}`;
      throw Object.assign(new PublicError(`${method} ${address} answered ${status}`), { status, refused: status < 500 });
    }
    return structuredClone(answer);
  }

  get context() {
    return { settings: this.settings, state: this.state, now: () => this.now, log: (line) => this.logged.push(line) };
  }

  later(work = () => {}, minutes = 1) {
    this.minutes += minutes;
    return work(this);
  }

  async plan() {
    return this.rules.plan(await this.rules.read(this.context), this.settings);
  }

  async run() {
    const actions = this.settings.dry_run ? [] : (await this.plan()).filter((action) => !action.dry_run);
    for (const action of actions) {
      await this.rules.apply(action, this.context);
    }
    if (this.rules.settle && !this.settings.dry_run) {
      await this.rules.settle(new Map(actions.map(({ key }) => [key, "done"])), this.context);
    }
    return actions.length;
  }

  async settle() {
    for (let runs = 0; runs < 5; runs += 1) {
      if ((await this.run()) === 0) {
        return;
      }
    }
    throw new Error("the sync does not come to rest");
  }

  get writes() {
    return this.calls.filter(({ method }) => method !== "GET").length;
  }
}

module.exports = { Engine, PublicError };
