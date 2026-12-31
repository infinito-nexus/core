"use strict";

const { readFileSync } = require("node:fs");
const { join } = require("node:path");

const SCHEMA = ["schema", "pair", "value", "item", "run", "run_by_sync"];

class Store {
  #sql = new Map();
  #ready = null;

  /**
   * @param {object} options
   * @param {import("pg").Pool} options.pool
   * @param {import("pg").Pool} [options.locks] what `exclusive` holds its connections from
   * @param {string} options.directory of the statements
   */
  constructor({ pool, locks, directory }) {
    this.pool = pool;
    this.locks = locks;
    this.directory = directory;
  }

  #statement(name) {
    if (!this.#sql.has(name)) {
      this.#sql.set(name, readFileSync(join(this.directory, `${name}.sql`), "utf8"));
    }
    return this.#sql.get(name);
  }

  async #migrate() {
    for (const name of SCHEMA) {
      await this.pool.query(this.#statement(`create/${name}`));
    }
  }

  /** @returns {Promise<void>} settled once the tables exist; a failed try is made again on the next call */
  ready() {
    this.#ready ??= this.#migrate().catch((error) => {
      this.#ready = null;
      throw error;
    });
    return this.#ready;
  }

  async #rows(name, values = []) {
    await this.ready();
    return (await this.pool.query(this.#statement(name), values)).rows;
  }

  /**
   * @param {string} sync
   * @param {() => Promise<T>} work
   * @returns {Promise<{held: boolean, result?: T}>} held is false when another process works on this sync
   * @template T
   */
  async exclusive(sync, work) {
    const client = await this.locks.connect();
    let broken;
    try {
      const { rows } = await client.query(this.#statement("lock/take"), [sync]);
      if (!rows[0].held) {
        return { held: false };
      }
      try {
        return { held: true, result: await work() };
      } finally {
        await client.query(this.#statement("lock/give"), [sync]).catch((error) => {
          broken = error;
        });
      }
    } finally {
      client.release(broken);
    }
  }

  /** @returns {object} the state of one sync, which reaches no other one */
  of(sync) {
    return {
      pairs: async (kind) =>
        (await this.#rows("pair/list", [sync, kind])).map((row) => ({ left: row.left_id, right: row.right_id, known: row.known })),
      savePair: (kind, { left, right, known }) =>
        this.#rows("pair/save", [sync, kind, String(left), String(right), JSON.stringify(known)]),
      dropPair: (kind, left) => this.#rows("pair/drop", [sync, kind, String(left)]),
      get: async (name) => (await this.#rows("value/get", [sync, name]))[0]?.value ?? null,
      set: (name, value) => this.#rows("value/set", [sync, name, JSON.stringify(value)]),
    };
  }

  /**
   * Keeps what an older program knew about a sync: everything at once, and only the first time.
   * What the sync knows already stays.
   * @param {string} sync
   * @param {object} memory
   * @param {{kind: string, left: string, right: string, known: object}[]} memory.pairs
   * @param {{name: string, value: any}[]} memory.values
   * @returns {Promise<boolean>} whether it was kept now
   */
  async takeOver(sync, { pairs, values }) {
    const rows = pairs.map(({ kind, left, right, known }) => ({ kind, left_id: left, right_id: right, known }));
    return (await this.#rows("take_over", [sync, JSON.stringify(rows), JSON.stringify(values)])).length > 0;
  }

  async items(sync) {
    return (await this.#rows("item/list", [sync])).map((row) => ({
      key: row.key,
      revision: row.revision,
      state: row.state,
      tries: row.tries,
      error: row.error,
      nextTryAt: row.next_try_at,
      mailedAt: row.mailed_at,
    }));
  }

  keepItem(sync, { key, revision, state, tries, error, nextTryAt }) {
    return this.#rows("item/keep", [sync, key, revision, state, tries, error, nextTryAt]);
  }

  clearItem(sync, key) {
    return this.#rows("item/clear", [sync, key]);
  }

  /**
   * @param {string} sync
   * @param {{key: string, revision: string}[]} items a mail named; one that failed anew since then waits for its own mail
   */
  markMailed(sync, items) {
    return this.#rows("item/mailed", [sync, items.map(({ key }) => key), items.map(({ revision }) => revision)]);
  }

  async beginRun(sync, cause, startedAt) {
    return (await this.#rows("run/begin", [sync, cause, startedAt]))[0].id;
  }

  finishRun(id, { finishedAt, changes, errors, message }) {
    return this.#rows("run/finish", [id, finishedAt, changes, errors, message]);
  }

  async lastFinished(sync) {
    return (await this.#rows("run/last_finished", [sync]))[0].finished_at;
  }

  async runs(sync, limit) {
    return (await this.#rows("run/list", [sync, limit])).map((row) => ({
      cause: row.cause,
      startedAt: row.started_at,
      finishedAt: row.finished_at,
      changes: row.changes,
      errors: row.errors,
      message: row.message,
    }));
  }

  pruneRuns(before) {
    return this.#rows("run/prune", [before]);
  }
}

module.exports = { Store };
