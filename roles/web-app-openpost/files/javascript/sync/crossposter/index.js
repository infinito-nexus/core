"use strict";

const { prepare } = require("./adapt");
const { fault, identity, refusal, routesOf, template } = require("./config");
const { courier } = require("./deliver");
const { verdict } = require("./follow");
const { mastodon } = require("./mastodon");
const { destinations, openpost } = require("./openpost");
const { peertube } = require("./peertube");
const { store } = require("./store");

const SOURCES = { mastodon, pixelfed: mastodon, peertube };
const UNDELIVERED = "undelivered post ";
const REMOVED = "the route was removed";
const STANDS_BY = "The crossposter that ran before Node-RED still holds its lock, so nothing is read or published";

module.exports = (helpers) => {
  const { PublicError, connect } = helpers;
  const runs = new WeakMap();

  function sources() {
    const made = new Map();
    return (route) => {
      if (!made.has(route.name)) {
        made.set(route.name, SOURCES[route.source.platform](route.source, helpers));
      }
      return made.get(route.name);
    };
  }

  /** @returns {Promise<object>} what is new on the route; `silent` when its source gave no answer */
  async function detect(route, { desk, rows, sourceOf }) {
    let source;
    try {
      const { connected, problem, ofSet } = destinations(route.targets, desk);
      const cursor = await rows.cursor(route.name, identity(route));
      const starts = cursor === null;
      if (problem && !(connected.length && (ofSet || !starts))) {
        throw new PublicError(problem);
      }
      source = sourceOf(route);
      return { route, problem, ...(starts ? { newest: await source.newestCursor() } : { cursor, connected, items: await source.fetch(cursor) }) };
    } catch (error) {
      return { route, error, silent: Boolean(source) };
    }
  }

  function planTargets({ route, problem }) {
    const text = `Route ${route.name} goes on with its other targets: ${problem}`;
    return problem ? [{ key: `targets of route ${route.name}`, revision: problem, text, error: new PublicError(text) }] : [];
  }

  function planRoute({ route, error, newest, cursor, connected, items }, settings) {
    const key = `route ${route.name}`;
    if (error) {
      return [{ key, revision: "", text: `${key} is paused`, error }];
    }
    if (newest !== undefined) {
      return [{ key, revision: "start", text: `Start ${key}; what is there already is not forwarded`, advance: { route, cursor: newest, entries: [] } }];
    }
    const refused = items.map((item) => ({ item, reason: refusal(route, item, settings.opt_out_tag) }));
    const entries = refused
      .filter(({ reason }) => !reason)
      .flatMap(({ item }) => connected.map(({ id, platform }) => ({ target: id, network: platform, payload: item })))
      .filter(({ network, payload }) => !prepare(payload, network, template(route, network), route.mode).skip);
    const next = items.at(-1)?.cursor ?? cursor;
    const text = `Queue ${entries.length} delivery(ies) of ${items.length} new post(s) for ${key}`;
    return items.length ? [{ key, revision: next, text, advance: { route, cursor: next, entries } }] : [];
  }

  function planPending(row, { route, silent, error } = {}, now) {
    const [key, revision] = [`post ${row.id}`, `${row.state} ${row.attempts}`];
    if (!route) {
      return { key, revision, text: `Give post ${row.id} up: ${REMOVED}`, close: { row, reason: REMOVED } };
    }
    const waiting = (silent || row.next_attempt_at > now) && {
      tries: row.attempts,
      error: silent ? `the source gives no answer: ${error.message}` : row.last_error,
      nextTryAt: row.next_attempt_at > now ? row.next_attempt_at : now,
    };
    return { key, revision, text: `Hand post ${row.id} to OpenPost for ${row.network}`, deliver: { row, route }, waiting };
  }

  function planOpen(row, publication, settings) {
    const [key, revision] = [`post ${row.id}`, `${row.state} ${row.attempts}`];
    try {
      const outcome = verdict(row, publication, settings.retry.max_attempts);
      return outcome ? [{ key, revision, text: `Close post ${row.id}: ${outcome.event}`, settle: { row, outcome } }] : [];
    } catch (error) {
      return [{ key, revision: `${revision} unanswered`, text: `Ask for publication ${row.publication_id} again`, error }];
    }
  }

  function planReport({ id, route, source_url, network, target, state, attempts, last_error }) {
    const text = `route ${route}: ${source_url} did not reach ${network} (account ${target}), ${state}: ${last_error}`;
    return { key: `${UNDELIVERED}${id}`, revision: state, text, error: Object.assign(new PublicError(text), { transient: false, tries: attempts }) };
  }

  return {
    check(settings) {
      const wrong = fault(settings);
      if (wrong) {
        throw new PublicError(wrong);
      }
    },

    async verify(settings) {
      this.check(settings);
      const client = await connect(settings.database);
      await client.end();
      const desk = await openpost(settings.openpost, helpers).desk();
      for (const { name, targets } of routesOf(settings)) {
        const { problem, ofSet } = destinations(targets, desk);
        if (problem && !ofSet) {
          throw new PublicError(`route '${name}': targets: ${problem}`);
        }
      }
    },

    async read(context) {
      const { settings, now } = context;
      const client = await connect(settings.database);
      const rows = store(client);
      const run = { client, rows };
      runs.set(context, run);
      run.held = await rows.lock();
      if (!run.held) {
        return { now: now(), routes: [], open: [], publications: new Map() };
      }
      run.sourceOf = sources();
      run.openpost = openpost(settings.openpost, helpers);
      run.desk = await run.openpost.desk();
      const routes = [];
      for (const route of routesOf(settings)) {
        routes.push(await detect(route, run));
      }
      const open = await rows.open(settings.platform);
      const publications = new Map();
      for (const { id, publication_id } of open.filter(({ state }) => ["drafted", "submitted"].includes(state))) {
        publications.set(id, await run.openpost.publication(publication_id).catch((error) => error));
      }
      return { now: now(), routes, open, publications };
    },

    plan({ now, routes, open, publications }, settings) {
      const known = new Map(routes.map((found) => [found.route.name, found]));
      return [
        ...routes.flatMap((route) => [...planTargets(route), ...planRoute(route, settings)]),
        ...open.flatMap((row) => {
          if (row.state === "pending") {
            return planPending(row, known.get(row.route), now);
          }
          return publications.has(row.id) ? planOpen(row, publications.get(row.id), settings) : planReport(row);
        }),
      ];
    },

    async apply({ error, advance, close, deliver, settle }, context) {
      if (error) {
        throw error;
      }
      const { rows, ...run } = runs.get(context);
      if (advance) {
        await rows.advance(advance.route.name, identity(advance.route), advance.cursor, advance.entries);
        return;
      }
      const posts = courier({ helpers, settings: context.settings, now: context.now, store: rows, ...run });
      if (close) {
        await posts.close(close.row, close.reason);
      } else if (settle) {
        await posts.settle(settle.row, settle.outcome);
      } else {
        await posts.deliver(deliver.row, deliver.route);
      }
    },

    async settle(results, context) {
      const { held, rows } = runs.get(context);
      for (const [key, outcome] of results) {
        if (outcome === "mailed" && key.startsWith(UNDELIVERED)) {
          await rows.markNotified(key.slice(UNDELIVERED.length));
        }
      }
      if (!held) {
        throw new PublicError(STANDS_BY);
      }
    },

    release: async (context) => runs.get(context)?.client.end(),
  };
};
