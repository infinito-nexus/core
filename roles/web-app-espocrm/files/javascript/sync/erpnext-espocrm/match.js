"use strict";

const NEW = "new";

/** @typedef {{id: string, number: string, proof: string, words: string[], fresh: boolean, able: boolean}} Entry
 *   number: the id of the other entry, as a person or the sync noted it
 *   proof: a value that only one company has, or nothing
 *   words: what two entries of the same company or person would have in common
 *   fresh: may be created in the other application without being told
 *   able: may be created there when a person asks for it
 */

function groupBy(entries, keysOf) {
  const groups = new Map();
  entries.forEach((entry) => keysOf(entry).forEach((key) => groups.set(key, [...(groups.get(key) ?? []), entry])));
  return groups;
}

const proofOf = ({ proof }) => (proof ? [proof] : []);
const wordsOf = ({ words }) => words;

/**
 * Finds out which entries of the two applications belong together.
 *
 * @param {Entry[]} lefts
 * @param {Entry[]} rights
 * @param {{left: string, right: string, known: object}[]} pairs what an earlier run joined
 * @param {(id: string) => string} [keptAs] what a pair holds in the place of the id of its left entry
 * @returns {{joined: {left: Entry, right: Entry, known: object|undefined}[],
 *   unclear: {left?: Entry, right?: Entry, reason: "number"|"proof"|"unknown"|"words"}[],
 *   create: {left: Entry[], right: Entry[]}}}
 */
function match(lefts, rights, pairs, keptAs = (id) => id) {
  const leftById = new Map(lefts.map((entry) => [entry.id, entry]));
  const present = new Set(lefts.map(({ id }) => keptAs(id)));
  const rightById = new Map(rights.map((entry) => [entry.id, entry]));
  const pairByRight = new Map(pairs.map((pair) => [pair.right, pair]));
  const noted = new Set(pairs.map(({ left, right }) => JSON.stringify([left, right])));
  const claims = new Map();
  const claim = (left, right) => claims.set(JSON.stringify([left.id, right.id]), { left, right });
  lefts.filter(({ number }) => rightById.has(number)).forEach((left) => claim(left, rightById.get(left.number)));
  rights.filter(({ number }) => leftById.has(number)).forEach((right) => claim(leftById.get(right.number), right));

  const claimsOfLeft = groupBy([...claims.values()], ({ left }) => [left.id]);
  const claimsOfRight = groupBy([...claims.values()], ({ right }) => [right.id]);
  const joined = [];
  const unclear = new Map();
  const report = (reason, left, right) => {
    const key = JSON.stringify([left?.id, right?.id]);
    unclear.set(key, unclear.get(key) ?? { left, right, reason });
  };
  const join = (left, right) => {
    const pair = pairByRight.get(right.id);
    const same = pair && (pair.left === keptAs(left.id) || !present.has(pair.left));
    joined.push({ left, right, known: same ? pair.known : undefined });
  };
  claims.forEach(({ left, right }) => {
    const single = claimsOfLeft.get(left.id).length === 1 && claimsOfRight.get(right.id).length === 1;
    single ? join(left, right) : report("number", left, right);
  });

  const isFree = (claimed) => (entry) => !claimed.has(entry.id) && ["", NEW].includes(entry.number);
  const isLost = (claimed) => (entry) => !claimed.has(entry.id) && !["", NEW].includes(entry.number);
  lefts
    .filter(isLost(claimsOfLeft))
    .filter(({ id, number }) => !noted.has(JSON.stringify([keptAs(id), number])))
    .forEach((left) => report("unknown", left));
  rights
    .filter(isLost(claimsOfRight))
    .filter(({ id, number }) => !noted.has(JSON.stringify([keptAs(number), id])))
    .forEach((right) => report("unknown", undefined, right));

  const freeLefts = new Set(lefts.filter(isFree(claimsOfLeft)));
  const freeRights = new Set(rights.filter(isFree(claimsOfRight)));
  const asks = ({ number }) => number !== NEW;
  const settled = new Set();
  const compare = (reason, keysOf, onlyOne) => {
    const leftGroups = groupBy(lefts, keysOf);
    const rightGroups = groupBy(rights, keysOf);
    leftGroups.forEach((sameLefts, key) => {
      const sameRights = rightGroups.get(key) ?? [];
      const open = (left, right) =>
        !settled.has(left) && !settled.has(right) && ((freeLefts.has(left) && asks(left)) || (freeRights.has(right) && asks(right)));
      const [left, right] = [sameLefts[0], sameRights[0]];
      const sure = onlyOne && sameLefts.length === 1 && sameRights.length === 1;
      if (sure && [left, right].every((entry) => (freeLefts.has(entry) || freeRights.has(entry)) && asks(entry))) {
        settled.add(left).add(right);
        join(left, right);
        return;
      }
      sameLefts.forEach((one) => sameRights.filter((other) => open(one, other)).forEach((other) => report(reason, one, other)));
    });
  };
  compare("proof", proofOf, true);
  compare("words", wordsOf, false);

  const doubtful = new Set([...unclear.values()].flatMap(({ left, right }) => [left, right]));
  const toCreate = (free) => [...free].filter((entry) => (asks(entry) ? entry.fresh && !settled.has(entry) && !doubtful.has(entry) : entry.able));
  return { joined, unclear: [...unclear.values()], create: { left: toCreate(freeLefts), right: toCreate(freeRights) } };
}

module.exports = { NEW, match };
