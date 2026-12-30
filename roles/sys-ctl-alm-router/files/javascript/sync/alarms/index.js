"use strict";

const { senders } = require("./senders");

const KIND = "alarm";
const FIELDS = ["id", "unit", "server", "level", "at"];
const DAY_MS = 86_400_000;

const OPEN = "open";
const SENT = "sent";
const UNKNOWN = "unknown";

module.exports = ({ PublicError, request, signed }) => {
  const ways = senders(request);

  function check(settings) {
    if (!settings.key || !settings.keep_days) {
      throw new PublicError("The key and keep_days are needed");
    }
    const incomplete = Object.keys(ways).filter((way) => settings[way] && !["url", "token", "to"].every((name) => settings[way][name]));
    if (incomplete.length > 0) {
      throw new PublicError(`Incomplete settings: ${incomplete.join(", ")}`);
    }
  }

  const notice = ({ headers, body }, settings) =>
    signed({ algorithm: "sha256", secret: settings.key, body, signature: headers["x-alarm-signature"] });

  const parse = (body) => JSON.parse(body.toString("utf8"));

  async function receive({ body }, { settings, state }) {
    const alarm = parse(body);
    if (!FIELDS.every((name) => typeof alarm[name] === "string") || !Array.isArray(alarm.ways) || !alarm.ways.every((way) => settings[way] && ways[way])) {
      throw new PublicError("The alarm is incomplete or names a way without settings");
    }
    if (!(await find(state, alarm.id))) {
      const known = { ...Object.fromEntries(FIELDS.map((name) => [name, alarm[name]])), ways: Object.fromEntries(alarm.ways.map((way) => [way, OPEN])) };
      await state.savePair(KIND, { left: alarm.id, right: alarm.id, known });
    }
  }

  const find = async (state, id) => (await state.pairs(KIND)).find(({ left }) => left === id)?.known;

  async function read({ settings, state, now }) {
    const alarms = [];
    for (const { left, known } of await state.pairs(KIND)) {
      if (now().getTime() - Date.parse(known.at) > settings.keep_days * DAY_MS) {
        await state.dropPair(KIND, left);
      } else {
        alarms.push(known);
      }
    }
    return alarms;
  }

  const plan = (alarms) =>
    alarms.flatMap(({ id, unit, server, ways: progress }) =>
      Object.keys(progress)
        .filter((way) => progress[way] === OPEN)
        .map((way) => ({ key: `${way} ${id}`, revision: "", text: `Pass the alarm of ${unit} on ${server} on to ${ways[way].title}`, id, way })),
    );

  async function apply({ id, way }, { settings, state }) {
    const alarm = await find(state, id);
    const mark = async (progress) => {
      alarm.ways[way] = progress;
      await state.savePair(KIND, { left: id, right: id, known: alarm });
    };
    await mark(UNKNOWN);
    try {
      await ways[way].send(settings[way], alarm);
    } catch (error) {
      if (error.refused) {
        await mark(OPEN);
      }
      throw error;
    }
    await mark(SENT);
  }

  async function answer({ body }, { state }) {
    const alarm = await find(state, parse(body).id);
    return { passed: Object.values(alarm.ways).every((progress) => progress === SENT) };
  }

  return { check, notice, receive, read, plan, apply, answer };
};
