"use strict";

const { PublicError } = require("./http");
const { delay } = require("./retry");

const READ = "read";
const REPORT = "report";
const DAY_SECONDS = 86_400;

/**
 * @param {Error} error
 * @returns {string} what a person may read; the text of a foreign error can hold a value of an item
 */
const describe = (error) => (error instanceof PublicError ? error.message : `${error.name || "Error"} in the rules of the sync`);

class Engine {
  #active = new Map();
  #running = new Map();

  /**
   * @param {object} options
   * @param {import("./store").Store} options.store
   * @param {{maxTries: number, baseSeconds: number, capSeconds: number}} options.retry
   * @param {number} options.retentionDays how long the entry of a run is kept
   * @param {(line: string) => void} options.log
   * @param {() => Date} [options.now]
   * @param {() => number} [options.random]
   */
  constructor({ store, retry, retentionDays, log, now = () => new Date(), random = Math.random }) {
    Object.assign(this, { store, retry, retentionDays, log, now, random });
  }

  /**
   * @param {string} id
   * @param {object} rules the module of the sync
   * @param {{interval_seconds: number, stale_seconds: number, dry_run: boolean}} settings
   */
  activate(id, rules, settings) {
    rules.check(settings);
    this.#active.set(id, { rules, settings, since: this.now() });
  }

  /**
   * @param {string} id
   * @param {object} rules the module that was activated; another one under the same name stays
   */
  deactivate(id, rules) {
    if (this.#active.get(id)?.rules === rules) {
      this.#active.delete(id);
    }
  }

  get active() {
    return [...this.#active.keys()].sort();
  }

  #sync(id) {
    const sync = this.#active.get(id);
    if (!sync) {
      throw new PublicError(`The sync ${id} is not active`);
    }
    return sync;
  }

  /** @returns {boolean} whether the notice is signed by the application it claims to come from */
  accepts(id, notice) {
    const { rules, settings } = this.#sync(id);
    return Boolean(rules.notice) && rules.notice(notice, settings) === true;
  }

  /** @returns {boolean} whether the sender of a notice waits for the result of the run it starts */
  answers(id) {
    return Boolean(this.#sync(id).rules.answer);
  }

  /**
   * @param {string} id
   * @param {{headers: object, body: Buffer}} notice an accepted one
   * @returns {Promise<object>} what the rules say about the notice after a run that knew it
   */
  async answer(id, notice) {
    const { rules } = this.#sync(id);
    const context = this.#context(id);
    await rules.receive(notice, context);
    if ((await this.run(id, "notice")) === null) {
      await this.#running.get(id)?.end;
    }
    return rules.answer(notice, context);
  }

  #context(id) {
    const { settings } = this.#sync(id);
    return { settings, state: this.store.of(id), now: this.now, log: (line) => this.log(`${id}: ${line}`) };
  }

  /**
   * @param {string} id
   * @param {string} cause what started the run
   * @returns {Promise<object|null>} the entry of the last run; null when a run is under way, which then runs once more
   */
  async run(id, cause) {
    this.#sync(id);
    const underWay = this.#running.get(id);
    if (underWay) {
      underWay.again = true;
      return null;
    }
    const running = { again: true };
    running.end = this.#untilQuiet(id, cause, running).finally(() => this.#running.delete(id));
    this.#running.set(id, running);
    return running.end;
  }

  async #untilQuiet(id, cause, running) {
    let entry = null;
    while (running.again && this.#active.has(id)) {
      running.again = false;
      entry = await this.#once(id, cause);
    }
    return entry;
  }

  async #once(id, cause) {
    const { held, result } = await this.store.exclusive(id, () => this.#work(id, cause));
    return held ? result : null;
  }

  async #work(id, cause) {
    const startedAt = this.now();
    const run = await this.store.beginRun(id, cause, startedAt);
    const outcome = { changes: 0, errors: 0, message: "" };
    try {
      await this.#carryOut(id, outcome);
    } catch (error) {
      this.#fault(id, error);
      outcome.errors += 1;
      outcome.message = describe(error);
    }
    const finishedAt = this.now();
    await this.store.finishRun(run, { ...outcome, finishedAt });
    await this.store.pruneRuns(new Date(finishedAt.getTime() - this.retentionDays * DAY_SECONDS * 1000));
    const items = await this.store.items(id);
    return {
      sync: id,
      cause,
      startedAt,
      finishedAt,
      ...outcome,
      unmailed: items.filter((item) => item.state === "failed" && !item.mailedAt),
      recipients: this.#active.get(id)?.settings.recipients ?? [],
    };
  }

  async #carryOut(id, outcome) {
    const { rules } = this.#sync(id);
    const context = this.#context(id);
    try {
      await this.#steps(id, rules, context, outcome);
    } finally {
      await rules.release?.(context);
    }
  }

  async #steps(id, rules, context, outcome) {
    const { settings, state } = context;
    const known = new Map((await this.store.items(id)).map((item) => [item.key, item]));

    let snapshot;
    const read = await this.#attempt(id, { key: READ, revision: "" }, known.get(READ), async () => {
      snapshot = await rules.read(context);
    });
    if (read.outcome !== "done") {
      outcome.errors += read.outcome === "waiting" ? 0 : 1;
      outcome.message = read.message;
      return;
    }

    const actions = rules.plan(snapshot, settings);
    if (settings.dry_run) {
      await state.set(REPORT, actions.map((action) => action.text));
      outcome.message = `Dry run: ${actions.length} change(s) would be made`;
      return;
    }

    const results = new Map();
    const pending = [];
    for (const action of actions) {
      if (action.dry_run) {
        pending.push(action.text);
        continue;
      }
      if (action.waiting) {
        await this.store.keepItem(id, { key: action.key, revision: action.revision, state: "waiting", ...action.waiting });
        results.set(action.key, "waiting");
        continue;
      }
      const result = await this.#attempt(id, action, known.get(action.key), () => rules.apply(action, context));
      results.set(action.key, result.outcome);
      outcome.changes += result.outcome === "done" ? 1 : 0;
      outcome.errors += result.outcome === "error" ? 1 : 0;
      outcome.message ||= result.outcome === "error" ? result.message : "";
    }
    await state.set(REPORT, pending);
    await this.#forget(id, known, new Set(actions.map((action) => action.key)));
    if (rules.settle) {
      await rules.settle(results, context);
    }
  }

  async #forget(id, known, planned) {
    for (const key of known.keys()) {
      if (key !== READ && !planned.has(key)) {
        await this.store.clearItem(id, key);
      }
    }
  }

  /**
   * @returns {Promise<{outcome: "done"|"waiting"|"kept"|"mailed"|"error", message: string}>}
   *   waiting: its next try is not due; kept: its last try failed; mailed: it failed and a mail named it; error: this try failed
   */
  async #attempt(id, { key, revision }, earlier, work) {
    const before = earlier?.revision === revision ? earlier : null;
    if (before?.state === "failed" && key !== READ) {
      return { outcome: before.mailedAt ? "mailed" : "kept", message: before.error };
    }
    if (before && before.nextTryAt > this.now()) {
      return { outcome: "waiting", message: before.error };
    }
    try {
      await work();
    } catch (error) {
      this.#fault(id, error, key);
      const tries = (before?.tries ?? 0) + 1;
      const last = tries >= this.retry.maxTries || error.transient === false;
      const longest = key === READ ? this.#sync(id).settings.stale_seconds : Infinity;
      const pause = Math.min(longest, delay(tries, error.headers ?? {}, this.now().getTime() / 1000, this.retry, this.random));
      const message = describe(error);
      await this.store.keepItem(id, {
        key,
        revision,
        state: last ? "failed" : "waiting",
        tries: error.tries ?? tries,
        error: message,
        nextTryAt: new Date(this.now().getTime() + pause * 1000),
      });
      return { outcome: "error", message };
    }
    if (earlier) {
      await this.store.clearItem(id, key);
    }
    return { outcome: "done", message: "" };
  }

  #fault(id, error, key = "run") {
    const place = String(error.stack || "").split("\n").find((line) => /^\s+at /.test(line)) ?? "";
    this.log(`${id}: ${key}: ${describe(error)}${place.trimEnd()}`);
  }

  /** @returns {Promise<string[]>} the active syncs whose last finished run is older than their limit */
  async stale() {
    const late = [];
    for (const [id, { settings, since }] of this.#active) {
      const last = (await this.store.lastFinished(id)) ?? since;
      const seen = Math.max(last.getTime(), since.getTime());
      if (this.now().getTime() - seen > settings.stale_seconds * 1000) {
        late.push(id);
      }
    }
    return late;
  }

  /** @returns {Promise<object[]>} per active sync its runs, failed items and the changes a dry run found */
  async overview(limit = 10) {
    return Promise.all(
      this.active.map(async (id) => ({
        id,
        dryRun: Boolean(this.#sync(id).settings.dry_run),
        runs: await this.store.runs(id, limit),
        items: await this.store.items(id),
        report: (await this.store.of(id).get(REPORT)) ?? [],
      })),
    );
  }
}

module.exports = { Engine, describe };
