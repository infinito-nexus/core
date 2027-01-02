"use strict";

const { mkdtemp, rm } = require("node:fs/promises");
const { tmpdir } = require("node:os");
const { join } = require("node:path");

const { prepare } = require("./adapt");
const { refusal, template } = require("./config");
const { destinations } = require("./openpost");
const { contentMark, idempotencyKey, transition } = require("./states");
const { endingOf } = require("./types");

const JPEG = "image/jpeg";

/**
 * @param {object} tools
 * @param {object} tools.helpers of the engine
 * @param {object} tools.settings of the sync
 * @param {object} tools.desk what OpenPost has connected
 * @param {object} tools.openpost
 * @param {object} tools.store
 * @param {(route: object) => object} tools.sourceOf
 * @param {() => Date} tools.now
 */
function courier({ helpers, settings, desk, openpost, store, sourceOf, now }) {
  const { PublicError, RefusedError, delay, download, toJpeg } = helpers;
  const { max_attempts, base_seconds, cap_seconds } = settings.retry;
  const failure = (message, details) => Object.assign(new PublicError(message), details);

  function nextTry(attempts, headers = {}) {
    const seconds = now().getTime() / 1000;
    return new Date((seconds + delay(attempts, headers, seconds, { baseSeconds: base_seconds, capSeconds: cap_seconds })) * 1000);
  }

  function destinationOf(route, id) {
    const { connected, problem, ofSet } = destinations(route.targets, desk);
    const found = connected.find((destination) => destination.id === id);
    if (!found) {
      const later = problem !== "" && !(ofSet && connected.length);
      throw failure(later ? problem : "the target account left the route", { transient: later });
    }
    return found;
  }

  async function load({ url, mime, jpeg }, { headers, base_url }, path) {
    const target = `${path}${endingOf(mime)}`;
    const own = URL.canParse(url) && new URL(url).origin === new URL(base_url).origin;
    try {
      await download(url, { target, headers: own ? headers : {}, trusted: settings.trusted });
    } catch (error) {
      if (error instanceof RefusedError || !(error instanceof PublicError)) {
        throw error;
      }
      throw failure(`the source media is not available yet: ${error.message}`, { transient: true, headers: error.headers });
    }
    if (!jpeg || mime === JPEG) {
      return { path: target, mime };
    }
    await toJpeg(target, `${path}-converted.jpg`);
    return { path: `${path}-converted.jpg`, mime: JPEG };
  }

  async function transferMedia(plan, source) {
    const folder = await mkdtemp(join(tmpdir(), "crossposter-"));
    try {
      const media = [];
      for (const [index, medium] of plan.media.entries()) {
        const file = await load(medium, source, join(folder, `media-${index}`));
        media.push({ media_id: await openpost.upload(file.path, file.mime), alt_text: medium.description });
      }
      return media;
    } finally {
      await rm(folder, { recursive: true, force: true });
    }
  }

  /** @returns {Promise<object>} the publication of the post; the draft of a route in auto holds the post as it is now */
  async function publication(row, route, destination, item, plan, kept) {
    const metadata = { crossposter_route: route.name, crossposter_source: item.url, crossposter_content: contentMark(plan) };
    const transfer = () => transferMedia(plan, { headers: sourceOf(route).headers, base_url: route.source.base_url });
    const media = kept ? null : await transfer();
    const found = kept ?? (await openpost.create(destination, plan, media, idempotencyKey(item.uri, destination.id, row.resends), metadata));
    if (found.status !== "draft" || route.mode === "review" || found.metadata?.crossposter_content === metadata.crossposter_content) {
      return found;
    }
    return openpost.rewrite(found, destination, plan, media ? media : await transfer(), metadata);
  }

  async function asItIsNow(row, route) {
    const item = await sourceOf(route).refresh(row.payload);
    const reason = refusal(route, item, settings.opt_out_tag);
    if (reason) {
      throw failure(`the route leaves the post out now: ${reason}`, { leftOut: true });
    }
    return item;
  }

  async function hand(row, route, progress) {
    const kept = row.publication_id ? await openpost.publication(row.publication_id) : null;
    if (kept && kept.status !== "draft") {
      return "submitted";
    }
    const item = await asItIsNow(row, route);
    const destination = destinationOf(route, row.target);
    const plan = prepare(item, destination.platform, template(route, destination.platform), route.mode);
    const created = await publication(row, route, destination, item, plan, kept);
    progress.publicationId = String(created.id);
    if (plan.draftOnly) {
      return "drafted";
    }
    if (created.status === "draft") {
      if (plan.media.length) {
        await openpost.awaitMedia(progress.publicationId);
        await asItIsNow(row, route);
      }
      await openpost.publishNow(created);
    }
    return "submitted";
  }

  const eventOf = (error, attempts) => {
    if (error.leftOut) {
      return "left_out";
    }
    if (error.transient === false) {
      return "permanent";
    }
    return attempts >= max_attempts ? "exhausted" : "transient";
  };

  return {
    async deliver(row, route) {
      const attempts = row.attempts + 1;
      const progress = { publicationId: row.publication_id };
      const keep = (event, error, next) => store.update(row.id, { state: transition("pending", event), ...progress, attempts, error, next });
      let event;
      try {
        event = await hand(row, route, progress);
      } catch (error) {
        if (!(error instanceof PublicError)) {
          throw error;
        }
        await keep(eventOf(error, attempts), error.message, nextTry(attempts, error.headers));
        if (error.leftOut) {
          return;
        }
        throw failure(`${row.source_url} to ${row.network}: ${error.message}`);
      }
      await keep(event, "", now());
    },

    close: (row, reason) =>
      store.update(row.id, {
        state: transition(row.state, "permanent"),
        publicationId: row.publication_id,
        attempts: row.attempts + 1,
        error: reason,
        next: now(),
      }),

    async settle(row, { event, attempts, error }) {
      if (event === "resend") {
        await store.resend(row.id, { attempts, error, next: nextTry(attempts) });
      } else {
        await store.update(row.id, { state: transition(row.state, event), publicationId: row.publication_id, attempts, error, next: now() });
      }
    },
  };
}

module.exports = { courier };
