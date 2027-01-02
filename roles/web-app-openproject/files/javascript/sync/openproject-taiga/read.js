"use strict";

const { refusal } = require("./access");
const { BOTH, KINDS, isEmpty, other, perSide, same } = require("./kinds");
const { Links, joinsByTitle } = require("./links");
const { compare } = require("./plan");
const { copied, talkSteps } = require("./talk");

const joinsOf = ({ left }) => `joins ${left}`;
const lookOf = ({ left }) => `looked ${left}`;
const creationOf = (kind, side, id) => `creating ${kind} ${side} ${id}`;

const stampsOf = ({ item }) => perSide((side) => item[side].stamp);

const onBoth = async (work) => {
  const [left, right] = await Promise.all(BOTH.map(work));
  return { left, right };
};

/**
 * @param {object} link
 * @param {{left: object, right: object}} learn values both sides hold now, per field
 * @returns {{left: string, right: string, known: object}} the pair to keep
 */
const pairOf = ({ item, known }, learn) => ({
  left: item.left.id,
  right: item.right.id,
  known: { ...known, ...perSide((side) => ({ ...known[side], ...learn[side] })) },
});

/**
 * @param {{kind: string, side: string, source: object, begun: {title: string, before?: string[]}}} creation
 * @param {object[]} candidates items of the other side that stand alone
 * @returns {object[]} those that may be the copy under another title; a version of OpenProject names no author, so the
 *   fields every copy of its kind has must be those of the source too
 */
const copiesOf = ({ kind, source, begun }, candidates) =>
  candidates
    .filter(({ id, mine }) => mine && !begun.before?.includes(id))
    .filter((item) => KINDS[kind].required.every((field) => same(item[field], source[field])));

/**
 * Joins what a run created that ended before it could keep the pair. What was created holds only
 * values of its source, so every difference comes from the source.
 *
 * @returns {Promise<object[]>} the creations whose copy may be one of `copies`, which has another title by now; none of
 *   them is created until a person made clear which one it is
 */
async function rejoin(places, links, state) {
  const open = [];
  for (const side of BOTH) {
    for (const source of links.alone(side)) {
      const begun = await state.get(creationOf(links.kind, side, source.id));
      const made = begun && links.alone(other(side)).find((item) => item.mine && item.title === begun.title);
      if (made) {
        const written = Object.fromEntries(KINDS[links.kind].fields.map((field) => [field, made[field] ?? null]));
        links.join({ [side]: source.id, [other(side)]: made.id }, { project: places, [other(side)]: written });
      } else if (begun) {
        open.push({ kind: links.kind, side, source, begun });
      }
    }
  }
  const unsure = open
    .map((creation) => ({ ...creation, copies: copiesOf(creation, links.alone(other(creation.side))) }))
    .filter(({ copies }) => copies.length > 0);
  unsure.forEach(({ side, source, copies }) => {
    links.hold(side, [source]);
    links.hold(other(side), copies);
  });
  return unsure;
}

const exists = (client, project, kind, id) =>
  client.get(project, kind, id).then(
    () => true,
    (error) => {
      if (error.status === 404) {
        return false;
      }
      throw error;
    },
  );

/** @returns {Promise<{gone: object[], strays: object[]}>} the halves whose other item cannot be found, and those where it only left */
async function sorted(clients, project, halves) {
  const sort = { gone: [], strays: [] };
  for (const half of halves) {
    const there = await exists(clients[half.gone], project[half.gone], half.kind, half.pair[half.gone]);
    sort[there ? "strays" : "gone"].push(half);
  }
  return sort;
}

const counterparts = (links) =>
  perSide((side) => new Map(links.map(({ item }) => [item[side].id, item[other(side)].id])));

/**
 * A pair belongs to the two projects it was made in. It is a former one when one of them has another counterpart now:
 * an item that is missing in the new project was not deleted.
 */
const isFormer = (places, { known }) => BOTH.filter((side) => known.project[side] === places[side]).length === 1;

async function forgetFormer(pairs, places, state) {
  for (const [kind, all] of Object.entries(pairs)) {
    for (const pair of all.filter((one) => isFormer(places, one))) {
      const { project } = pair.known;
      if ((await state.get(joinsOf(project)))?.with === project.right) {
        await state.set(joinsOf(project), null);
      }
      await state.dropPair(kind, pair.left);
    }
  }
}

/**
 * Pairs the items of every kind. A kind that is new to the sync waits when both applications hold
 * items already, until its joins were read and confirmed.
 */
async function pairItems(clients, project, { settings, state }, pairs, confirmed) {
  const { places } = project;
  const stored = await state.get(joinsOf(places));
  const kept = stored?.with === places.right ? stored.kinds : null;
  const off = (kind) => BOTH.find((side) => !project[side].items[kind]);
  const active = Object.keys(KINDS).filter((kind) => !off(kind));
  const fresh = active.filter((kind) => !kept?.[kind]);
  const filled = (side) => fresh.some((kind) => project[side].items[kind].length > 0);
  const waiting = !confirmed && BOTH.every(filled) ? fresh : [];
  const joins = { ...kept };
  const halves = [];
  const result = { off: [], links: [], pairs: {}, single: {}, unsure: [], waiting };
  for (const kind of Object.keys(KINDS)) {
    if (off(kind)) {
      result.off.push({ kind, side: off(kind) });
      result.pairs[kind] = counterparts([]);
      continue;
    }
    const own = pairs[kind].filter((pair) => !isFormer(places, pair));
    const links = new Links(places, kind, perSide((side) => project[side].items[kind]), own);
    result.unsure.push(...(await rejoin(places, links, state)));
    joins[kind] ??= joinsByTitle(perSide((side) => links.alone(side)));
    joins[kind].forEach(([left, right]) => links.join({ left, right }, { project: places }));
    result.links.push(...links.found);
    result.pairs[kind] = counterparts(kept && waiting.includes(kind) ? [] : links.found);
    result.single[kind] = perSide((side) => links.alone(side));
    halves.push(...links.halves);
  }
  if (waiting.length === 0 && !settings.dry_run) {
    if (fresh.length > 0) {
      await state.set(joinsOf(places), { with: places.right, kinds: joins });
    }
    await forgetFormer(pairs, places, state);
  }
  return { ...result, ...(await sorted(clients, project, halves)) };
}

async function look(clients, project, all) {
  for (const link of project.links.filter(({ kind }) => KINDS[kind].talk)) {
    const { kind, item, known } = link;
    link.moved = all || !same(known.seen, stampsOf(link));
    if (link.moved) {
      item.right = await clients.right.get(project.right, kind, item.right.id);
      link.talk = await onBoth((side) => clients[side].talk(project[side], kind, item[side]));
    } else {
      item.right.text = known.right.text;
    }
  }
}

/**
 * @param {object} clients
 * @param {object} context of the engine
 * @param {Record<string, object[]>} pairs per kind
 * @param {{openproject: string, taiga: string, confirmed: boolean}} entry of the settings
 * @returns {Promise<object>} the state of the project in both applications
 */
async function readProject(clients, context, pairs, entry) {
  const { settings, state, now } = context;
  const project = {
    key: entry.openproject,
    megabytes: settings.file_megabytes,
    people: { left: settings.people.openproject, right: settings.people.taiga },
    statuses: Object.fromEntries(
      Object.entries(settings.statuses).map(([kind, rows]) => [kind, rows.map((row) => ({ left: row.openproject, right: row.taiga }))]),
    ),
    left: await clients.left.read(entry.openproject),
    right: await clients.right.read(entry.taiga, new Map(pairs.story.map(({ right, known }) => [right, known.right?.epic]))),
  };
  const refused = refusal(project, entry, project.people);
  if (refused) {
    return { key: project.key, refused, links: [], waiting: [] };
  }
  project.places = perSide((side) => project[side].place);
  Object.assign(project, await pairItems(clients, project, context, pairs, entry.confirmed));
  const looked = await state.get(lookOf(project.places));
  project.whole = !looked || now() - Date.parse(looked) >= settings.recheck_seconds * 1000;
  await look(clients, project, project.whole);
  for (const link of project.links) {
    for (const field of compare(project, link).unsettled) {
      link.times[field] = await onBoth((side) => clients[side].changedAt(project[side], link.kind, link.item[side], field));
    }
  }
  return project;
}

/**
 * Keeps what both sides already agree on, so that the next change of one side counts as a change,
 * and that a pair without any difference needs no look before one of its items moves.
 */
async function keepEqual(project, { state, now }) {
  for (const link of project.links.filter(({ kind, joined }) => !joined && !project.waiting.includes(kind))) {
    const { learn, write } = compare(project, link);
    if (BOTH.some((side) => !isEmpty(write[side]))) {
      continue;
    }
    const pair = pairOf(link, learn);
    if (link.moved && talkSteps(link, project.megabytes).every((step) => step.dry_run)) {
      Object.assign(pair.known, { seen: stampsOf(link), copied: copied(link) });
    }
    if (!same(pair.known, link.known)) {
      await state.savePair(link.kind, pair);
      link.known = pair.known;
    }
  }
  if (project.whole) {
    await state.set(lookOf(project.places), now().toISOString());
  }
}

module.exports = { creationOf, keepEqual, onBoth, pairOf, readProject };
