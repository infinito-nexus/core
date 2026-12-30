"use strict";

const { BOTH, KINDS, LABELS, SIDES, goneFrom, isEmpty, other, perSide, same } = require("./kinds");
const { fieldsOf } = require("./plan");
const { creationOf, pairOf } = require("./read");
const { shown } = require("./words");

const kept = (project, { field, side, value }) =>
  `Both applications changed the ${LABELS[field]}. The later change stands. The value of ${SIDES[side]} was:\n\n${shown(project, field, side, value)}`;

/** @param {{PublicError: ErrorConstructor}} helpers of the engine */
function carryOut({ PublicError }) {
  async function create(clients, { project, kind, from, item }, state) {
    const to = other(from);
    const source = item.text === undefined ? await clients[from].get(project[from], kind, item.id) : item;
    const fields = fieldsOf(project, kind, from, source);
    const mark = creationOf(kind, from, item.id);
    await state.set(mark, { title: fields.title });
    const made = await clients[to].create(project[to], kind, fields);
    const seen = Object.fromEntries(Object.keys(fields).map((field) => [field, source[field]]));
    const given = Object.fromEntries(KINDS[kind].fields.map((field) => [field, made[field] ?? null]));
    await state.savePair(kind, { [from]: item.id, [to]: made.id, known: { project: project.places, [from]: seen, [to]: given } });
    project.pairs[kind][from].set(item.id, made.id);
    project.pairs[kind][to].set(made.id, item.id);
    await state.set(mark, null);
  }

  /** Comments and children give an item another version, so it is read again before it is changed. */
  async function current(client, project, kind, item, fields) {
    const now = await client.get(project, kind, item.id);
    if (Object.keys(fields).some((field) => !same(now[field], item[field]))) {
      throw new PublicError(`${kind} ${item.label} changed during the run`);
    }
    return now;
  }

  async function link(clients, { project, link: pair, found }, state) {
    const { kind, item } = pair;
    for (const lost of found.lost) {
      for (const side of BOTH) {
        await clients[side].comment(project[side], kind, item[side], kept(project, lost));
      }
    }
    const learn = perSide((side) => ({ ...found.learn[side] }));
    for (const side of BOTH.filter((entry) => !isEmpty(found.write[entry]))) {
      const fields = found.write[side];
      const target = await current(clients[side], project[side], kind, item[side], fields);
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
      await clients[to].upload(project[to], kind, item[to], { name: file.name, text, bytes });
    } else if (copy) {
      await clients[to].rewrite(project[to], kind, item[to], copy, text);
    } else {
      await clients[to].comment(project[to], kind, item[to], text);
    }
  }

  async function close(clients, { project, kind, gone, item, pair }, state) {
    const side = other(gone);
    const text = `It was ${goneFrom(kind, gone)}. The sync closed it here and does not follow it any more.`;
    await clients[side].comment(project[side], kind, item, text);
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
