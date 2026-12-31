"use strict";

const { BOTH, other, perSide, same } = require("./kinds");

/**
 * @param {{left: object[], right: object[]}} items that stand alone
 * @returns {[string, string][]} the ids of the items whose title exists once on each side
 */
function joinsByTitle({ left, right }) {
  const alone = (items, title) => {
    const found = items.filter((item) => item.title === title);
    return found.length === 1 ? found[0] : null;
  };
  return left.flatMap((item) => {
    const match = alone(left, item.title) && alone(right, item.title);
    return match ? [[item.id, match.id]] : [];
  });
}

class Links {
  /**
   * @param {{left: string, right: string}} places the two projects, each by its id and the time it was made
   * @param {string} kind
   * @param {{left: object[], right: object[]}} items
   * @param {{left: string, right: string, known: object}[]} pairs of every project
   */
  constructor(places, kind, items, pairs) {
    this.kind = kind;
    this.found = [];
    this.halves = [];
    this.held = perSide(() => new Set());
    this.items = perSide((side) => new Map(items[side].map((item) => [item.id, item])));
    this.paired = perSide((side) => new Set(pairs.map((pair) => pair[side])));
    for (const pair of pairs.filter(({ known }) => same(known.project, places) && !known.gone)) {
      const present = BOTH.filter((side) => this.items[side].has(pair[side]));
      if (present.length === 2) {
        this.#add(pair, pair.known, false);
      } else if (present.length === 1) {
        this.halves.push({ kind, gone: other(present[0]), item: this.items[present[0]].get(pair[present[0]]), pair });
      }
    }
  }

  #add(ids, known, joined) {
    this.found.push({ kind: this.kind, item: perSide((side) => this.items[side].get(ids[side])), known, joined, times: {} });
  }

  join(ids, known) {
    if (BOTH.some((side) => this.paired[side].has(ids[side]) || !this.items[side].has(ids[side]))) {
      return;
    }
    BOTH.forEach((side) => this.paired[side].add(ids[side]));
    this.#add(ids, known, true);
  }

  /**
   * @param {"left"|"right"} side
   * @param {object[]} items that `alone` leaves out from now on
   */
  hold(side, items) {
    items.forEach(({ id }) => this.held[side].add(id));
  }

  alone(side) {
    return [...this.items[side].values()].filter(({ id }) => !this.paired[side].has(id) && !this.held[side].has(id));
  }
}

module.exports = { Links, joinsByTitle };
