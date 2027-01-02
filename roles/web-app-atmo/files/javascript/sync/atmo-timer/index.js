"use strict";

const BEAT = "beat";
const CYCLE = "cycle";
const SILENCE = "silence";

/**
 * The timer of atmo: one ingest cycle per run, the next one only after a pause, and one failed item
 * once no cycle has succeeded for `stale_seconds`. A timer that starts, or starts again after that
 * time, first waits as long as a cycle of the sidecar can still take.
 */
module.exports = ({ PublicError, request }) => ({
  check({ url, secret, interval_seconds: interval, timeout_seconds: timeout }) {
    if (!url || !secret || !(interval > 0) || !(timeout > 0)) {
      throw new PublicError("The address, the secret, the interval and the timeout of atmo's cycle are needed");
    }
  },

  async read({ settings, state, now }) {
    const at = now().getTime();
    if (settings.dry_run) {
      return { at, next: at, succeeded: at };
    }
    const last = await state.get(BEAT);
    const goesOn = last && at - last.seen <= settings.stale_seconds * 1000;
    const beat = goesOn ? { ...last, seen: at } : { next: at + settings.timeout_seconds * 1000, succeeded: at, seen: at };
    await state.set(BEAT, beat);
    return { at, ...beat };
  },

  plan({ at, next, succeeded }, { stale_seconds: stale }) {
    const actions = [];
    if (at >= next) {
      actions.push({ key: CYCLE, revision: String(at), text: "Let atmo take in the new events" });
    }
    if (at - succeeded > stale * 1000) {
      actions.push({ key: SILENCE, revision: String(succeeded), text: "Report that atmo takes in no events" });
    }
    return actions;
  },

  async apply({ key, revision }, { settings, state, now }) {
    const beat = await state.get(BEAT);
    if (key === SILENCE) {
      if (String(beat.succeeded) === revision) {
        const since = new Date(beat.succeeded).toISOString();
        throw Object.assign(new PublicError(`atmo has taken in no events since ${since}`), { transient: false });
      }
      return;
    }
    try {
      await request(settings.url, {
        method: "POST",
        headers: { "X-Cron-Secret": settings.secret },
        json: {},
        timeoutSeconds: settings.timeout_seconds,
      });
      beat.succeeded = now().getTime();
    } catch (error) {
      throw Object.assign(error, { transient: true });
    } finally {
      beat.next = now().getTime() + (settings.interval_seconds / 2) * 1000;
      await state.set(BEAT, beat);
    }
  },
});
