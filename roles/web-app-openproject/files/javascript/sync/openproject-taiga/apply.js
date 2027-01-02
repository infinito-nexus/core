"use strict";

const { BOTH, KINDS, LABELS, SIDES, goneFrom, isEmpty, other, perSide, same } = require("./kinds");
const { fieldsOf } = require("./plan");
const { creationOf, onBoth, pairOf } = require("./read");
const { shown } = require("./words");

const kept = (project, { field, side, value }) =>
  `Both applications changed the ${LABELS[field]}. The later change stands. The value of ${SIDES[side]} was:\n\n${shown(project, field, side, value)}`;

/** @param {{PublicError: ErrorConstructor}} helpers of the engine */
function carryOut({ PublicError }) {
  async function inside(client, project, kind, { id }) {
    const now = await client.get(project, kind, id);
    if (now.project !== project.id) {
      throw new PublicError(`${kind} ${now.label} left the project during the run`);
    }
    return now;
  }

  const bothInside = (clients, project, kind, item) =>
    onBoth((side) => inside(clients[side], project[side], kind, item[side]));

  async function create(clients, { project, kind, from, item }, state) {
    const to = other(from);
    const source = await inside(clients[from], project[from], kind, item);
    const fields = fieldsOf(project, kind, from, source);
    const mark = creationOf(kind, from, item.id);
    const before = project.single[kind][to].filter(({ mine }) => mine).map(({ id }) => id);
    await state.set(mark, { title: fields.title, before });
    const made = await clients[to].create(project[to], kind, fields);
    const seen = Object.fromEntries(Object.keys(fields).map((field) => [field, source[field]]));
    const given = Object.fromEntries(KINDS[kind].fields.map((field) => [field, made[field] ?? null]));
    await state.savePair(kind, { [from]: item.id, [to]: made.id, known: { project: project.places, [from]: seen, [to]: given } });
    project.pairs[kind][from].set(item.id, made.id);
    project.pairs[kind][to].set(made.id, item.id);
    await state.set(mark, null);
  }

  /** Comments and children give an item another version, so it is read again before it is changed. */
  async function current(clients, project, side, kind, item, fields) {
    const { [side]: now } = await bothInside(clients, project, kind, item);
    if (Object.keys(fields).some((field) => !same(now[field], item[side][field]))) {
      throw new PublicError(`${kind} ${now.label} changed during the run`);
    }
    return now;
  }

  async function link(clients, { project, link: pair, found }, state) {
    const { kind, item } = pair;
    for (const lost of found.lost) {
      for (const side of BOTH) {
        await bothInside(clients, project, kind, item);
        await clients[side].comment(project[side], kind, item[side], kept(project, lost));
      }
    }
    const learn = perSide((side) => ({ ...found.learn[side] }));
    for (const side of BOTH.filter((entry) => !isEmpty(found.write[entry]))) {
      const fields = found.write[side];
      const target = await current(clients, project, side, kind, item, fields);
      const saved = await clients[side].update(project[side], kind, target, fields);
      Object.keys(fields).forEach((field) => Object.assign(learn[side], { [field]: saved[field] ?? null }));
    }
    await state.savePair(kind, pairOf(pair, learn));
  }

  async function talk(clients, { project, link: { kind, item }, step }) {
    const { to, copy, file, text } = step;
    if (file) {
      const from = other(to);
      const bytes = await clients[from].download(project[from], kind, file);
      await bothInside(clients, project, kind, item);
      await clients[to].upload(project[to], kind, item[to], { name: file.name, text, bytes });
      return;
    }
    await bothInside(clients, project, kind, item);
    if (copy) {
      await clients[to].rewrite(project[to], kind, item[to], copy, text);
    } else {
      await clients[to].comment(project[to], kind, item[to], text);
    }
  }

  async function close(clients, { project, kind, gone, item, pair }, state) {
    const side = other(gone);
    const text = `It was ${goneFrom(kind, gone)}. The sync closed it here and does not follow it any more.`;
    await inside(clients[side], project[side], kind, item);
    await clients[side].comment(project[side], kind, item, text);
    await inside(clients[side], project[side], kind, item);
    await clients[side].close(project[side], kind, item, SIDES[gone]);
    await state.savePair(kind, { ...pair, known: { ...pair.known, gone } });
  }

  function fail(clients, { error }) {
    throw error;
  }

  function refuse(clients, { text }) {
    throw Object.assign(new PublicError(text), { transient: false });
  }

  return { close, create, fail, link, refuse, talk };
}

module.exports = { carryOut };
