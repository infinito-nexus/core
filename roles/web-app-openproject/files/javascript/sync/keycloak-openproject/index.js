"use strict";

const { keycloak } = require("./keycloak");
const { openproject } = require("./openproject");

const START = "start";
const END = "end";
const MEMORY = "accounts";
const COUNT = "lists today";
const PLACE = "{account}";
const NEEDED = [
  "keycloak.url",
  "keycloak.realm",
  "keycloak.client",
  "keycloak.secret",
  "openproject.url",
  "openproject.token",
  "project.identifier",
  "group",
  "type",
  "limit_per_day",
];

const at = (settings, path) => path.split(".").reduce((value, part) => value?.[part], settings);
const lefts = (pairs) => new Set(pairs.map(({ left }) => left));
const ids = (accounts) => accounts.map(({ id }) => id);

/**
 * @param {{known: string[]}|{from: number}} memory the accounts of the first look; a memory of the former version holds
 *   only the moment of that look
 * @param {object[]} accounts that are there now
 * @returns {string[]} the accounts among them that were there at the first look
 */
const knownOf = ({ known, from }, accounts) => (known ? known : ids(accounts.filter(({ created }) => created <= from)));

module.exports = (helpers) => {
  const { PublicError } = helpers;
  let seen;

  function check(settings) {
    const missing = NEEDED.filter((path) => !at(settings, path));
    if (missing.length > 0) {
      throw new PublicError(`Missing settings: ${missing.join(", ")}`);
    }
    for (const kind of [START, END]) {
      const { title, tasks } = settings.lists[kind];
      if (!title?.includes(PLACE) || !tasks?.length) {
        throw new PublicError(`The list ${kind} needs a title with ${PLACE} and at least one task`);
      }
    }
  }

  async function read({ settings, state, now }) {
    const { project, group, type } = settings;
    const time = now();
    const today = time.toISOString().slice(0, 10);
    const target = await openproject(helpers, settings.openproject).project(project.identifier, group, type);
    const accounts = await keycloak(helpers, settings.keycloak).accounts();
    const count = await state.get(COUNT);
    const used = count?.day === today ? count.lists : 0;
    seen = { accounts, today, used };
    return {
      accounts,
      target,
      today,
      room: Math.max(0, settings.limit_per_day - used),
      memory: await state.get(MEMORY),
      started: lefts(await state.pairs(START)),
      ended: lefts(await state.pairs(END)),
    };
  }

  const complain = (key, revision, problem) => ({ key, revision, text: problem, problem });

  function plan({ accounts, target, today, room, memory, started, ended }, { ignore, limit_per_day: limit }) {
    if (target.problem) {
      return [complain("project", `${today} ${target.problem}`, target.problem)];
    }
    if (!memory) {
      const locked = accounts.filter((account) => account.locked).length;
      const text = `Leave the ${accounts.length} accounts that are there without a list, ${locked} of them locked`;
      return [{ key: "first look", revision: text, text, dry_run: true }];
    }
    const heeded = accounts.filter(({ name }) => !ignore.includes(name));
    const known = new Set(knownOf(memory, accounts));
    const fresh = heeded.filter(({ id }) => !known.has(id) && !started.has(id));
    const left = heeded.filter((account) => account.locked && !fresh.includes(account) && !ended.has(account.id) && !memory.locked.includes(account.id));
    const wanted = [
      ...left.map((account) => ({ ...account, kind: END })),
      ...fresh.toSorted((one, two) => one.created - two.created).map((account) => ({ ...account, kind: START })),
    ];
    const actions = wanted.slice(0, room).map((entry) => ({
      ...entry,
      key: `${entry.kind} ${entry.id}`,
      revision: today,
      text: `Make the list "${entry.kind}" for the account ${entry.id}`,
      target,
    }));
    const flood = `More than ${limit} accounts came or were locked today, the lists of the others wait until tomorrow`;
    return wanted.length > room ? [...actions, complain("flood", today, flood)] : actions;
  }

  async function apply({ kind, id, name, locked, target, problem }, { settings, state }) {
    if (problem) {
      throw Object.assign(new PublicError(problem), { transient: false });
    }
    const { title, tasks } = settings.lists[kind];
    const named = (text) => text.replaceAll(PLACE, name);
    const { id: right, made } = await openproject(helpers, settings.openproject).list(target, named(title), tasks.map(named));
    if (kind === START && locked) {
      const memory = await state.get(MEMORY);
      await state.set(MEMORY, { ...memory, locked: [...memory.locked, id] });
    }
    const before = (await state.pairs(kind)).find((pair) => pair.right === right);
    if (before) {
      await state.dropPair(kind, before.left);
    }
    await state.savePair(kind, { left: id, right, known: {} });
    seen.used += made ? 1 : 0;
    await state.set(COUNT, { day: seen.today, lists: seen.used });
  }

  async function settle(results, { state }) {
    const { accounts } = seen;
    const open = new Set(accounts.filter(({ locked }) => !locked).map(({ id }) => id));
    for (const { left } of (await state.pairs(END)).filter((pair) => open.has(pair.left))) {
      await state.dropPair(END, left);
    }
    const memory = await state.get(MEMORY);
    const next = memory
      ? { known: knownOf(memory, accounts), locked: memory.locked.filter((id) => !open.has(id)) }
      : { known: ids(accounts), locked: ids(accounts.filter(({ locked }) => locked)) };
    await state.set(MEMORY, next);
  }

  return { apply, check, plan, read, settle };
};
