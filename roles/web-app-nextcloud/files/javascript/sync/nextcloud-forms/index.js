"use strict";

const { espocrm } = require("./espocrm");
const { forms } = require("./forms");
const { fault, says, values } = require("./table");
const { zammad } = require("./zammad");

const KIND = "answer";
const OVERLAP = 3600;
const TARGETS = { zammad, espocrm };
const NEEDED = ["nextcloud.url", "nextcloud.account", "nextcloud.token"];

const at = (settings, path) => path.split(".").reduce((value, part) => value?.[part], settings);
const nameOf = ({ owner, title }) => `${owner}/${title}`;
const memoryOf = (form) => `form ${nameOf(form)}`;
const pairOf = (hash, answer) => `${hash}/${answer}`;
const markOf = (hash, answer) => `Answer ${answer} of form ${hash}`;
const secondsOf = (date) => Math.floor(date.getTime() / 1000);

module.exports = (helpers) => {
  const { PublicError } = helpers;
  let seen;

  function check(settings) {
    const { target } = settings;
    const missing = [...NEEDED, `${target}.url`, `${target}.token`].filter((path) => !at(settings, path));
    if (missing.length > 0) {
      throw new PublicError(`Missing settings: ${missing.join(", ")}`);
    }
    settings.forms.forEach((form) => checkForm(form, TARGETS[target]));
    if (new Set(settings.forms.map(nameOf)).size !== settings.forms.length) {
      throw new PublicError("A form stands in the settings twice");
    }
  }

  function checkForm(form, { extra, needs, takes, text }) {
    const fields = form.fields ?? {};
    const absent = ["owner", "title", "notice", ...extra].filter((name) => !form[name]).concat(needs.filter((name) => !fields[name]));
    const unknown = Object.keys(fields).filter((name) => ![...needs, ...takes, text].includes(name));
    const crowded = Object.keys(fields).filter((name) => name !== text && Array.isArray(fields[name]));
    const wrong = [
      [absent, "A form needs"],
      [unknown, "A form cannot fill"],
      [crowded, "Only one question can fill"],
      [form.limit_per_day > 0 ? [] : ["limit_per_day"], "A form needs a number above 0 as"],
    ].find(([names]) => names.length > 0);
    if (wrong) {
      throw new PublicError(`${wrong[1]} ${wrong[0].join(", ")}`);
    }
  }

  /**
   * Only answers given after the form said where they go are looked at, because nobody told the people before. A form is
   * remembered by its random hash, because a Nextcloud that is set up anew counts its forms and answers from one again.
   */
  async function look(wanted, { source, offered, state, now, target }) {
    const { title, notice, fields, limit_per_day: limit } = wanted;
    const problem = (text) => ({ wanted, problem: `The form "${title}" ${text}` });
    const kept = await state.get(memoryOf(wanted));
    const form = await source.pick(offered, wanted, kept?.hash);
    if (!form) {
      const renamed = offered.find(({ hash }) => hash === kept?.hash);
      if (!renamed || !says((await source.read(renamed.id)).description, notice)) {
        await state.set(memoryOf(wanted), null);
      }
      return problem(`of ${wanted.owner} is not shared with the account of the sync`);
    }
    if (!says(form.description, notice)) {
      await state.set(memoryOf(wanted), null);
      return problem("does not say in its description where the answers go");
    }
    const wrong = fault(form.questions, fields);
    if (wrong) {
      return problem(wrong);
    }
    const today = now.toISOString().slice(0, 10);
    const { hash } = form;
    const before = kept?.hash === hash ? kept : { from: secondsOf(now) };
    const memory = { hash, from: before.from, day: today, used: before.day === today ? before.used : 0 };
    await state.set(memoryOf(wanted), memory);
    const answers = await source.answers(form.id, memory.from);
    if (!answers) {
      return problem("got so many answers that none is carried over. Delete the junk in Nextcloud");
    }
    const done = new Set((await state.pairs(KIND)).map(({ left }) => left));
    const open = answers
      .filter(({ id }) => !done.has(pairOf(hash, id)))
      .map((answer) => ({
        id: answer.id,
        timestamp: answer.timestamp,
        key: `answer ${pairOf(hash, answer.id)}`,
        mark: markOf(hash, answer.id),
        ...values(form.questions, fields, TARGETS[target].most, answer),
      }));
    return { wanted, today, memory, open, link: source.linkTo(form), room: Math.max(0, limit - memory.used) };
  }

  async function read({ settings, state, now }) {
    const source = forms(helpers, settings.nextcloud);
    const around = { source, offered: await source.shared(), state, now: now(), target: settings.target };
    const entries = [];
    for (const wanted of settings.forms) {
      entries.push(await look(wanted, around));
    }
    seen = { entries, at: secondsOf(around.now) };
    return entries;
  }

  const complain = (key, revision, problem) => ({ key, revision, text: problem, problem });

  const plan = (entries, { target }) =>
    entries.flatMap(({ wanted, problem, today, memory, open, room, link }) => {
      if (problem) {
        return [complain(`form ${nameOf(wanted)}`, problem, problem)];
      }
      const actions = open.slice(0, room).map((answer) => ({
        ...answer,
        revision: `${answer.timestamp} ${today}`,
        text: `Make a ${TARGETS[target].makes} out of answer ${answer.id} of the form "${wanted.title}"`,
        link,
        wanted,
        hash: memory.hash,
      }));
      const flood = `The form "${wanted.title}" got more than ${wanted.limit_per_day} answers today, the rest waits until tomorrow`;
      return open.length > room ? [...actions, complain(`flood ${nameOf(wanted)}`, today, flood)] : actions;
    });

  async function apply(action, { settings, state }) {
    if (action.problem) {
      throw Object.assign(new PublicError(action.problem), { transient: false });
    }
    const target = TARGETS[settings.target].connect(helpers, settings[settings.target]);
    const right = (await target.find(action.mark)) ?? (await target.write(action));
    await state.savePair(KIND, { left: pairOf(action.hash, action.id), right, known: {} });
    const memory = await state.get(memoryOf(action.wanted));
    await state.set(memoryOf(action.wanted), { ...memory, used: memory.used + 1 });
  }

  async function settle(results, { state }) {
    for (const { wanted, memory, open } of seen.entries.filter(({ problem }) => !problem)) {
      const waiting = open.filter(({ key }) => results.get(key) !== "done").map(({ timestamp }) => timestamp);
      const from = Math.max(memory.from, Math.min(seen.at - OVERLAP, ...waiting));
      await state.set(memoryOf(wanted), { ...(await state.get(memoryOf(wanted))), from });
    }
  }

  return { apply, check, plan, read, settle };
};
