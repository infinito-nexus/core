"use strict";

const SIDES = { left: "OpenProject", right: "Taiga" };
const BOTH = Object.keys(SIDES);

const ITEM = ["title", "text", "status", "person"];
const KINDS = {
  sprint: { fields: ["title", "start", "end"], required: ["start", "end"], talk: false },
  epic: { fields: ITEM, required: [], talk: true },
  story: { fields: [...ITEM, "due", "sprint", "epic"], required: [], talk: true },
  task: { fields: [...ITEM, "due", "story"], required: [], talk: true },
  issue: { fields: [...ITEM, "due", "sprint"], required: [], talk: true },
};
const REFERENCES = ["sprint", "epic", "story"];
const LABELS = {
  title: "title",
  text: "text",
  status: "status",
  person: "assigned person",
  due: "due date",
  start: "start date",
  end: "end date",
  sprint: "sprint",
  epic: "epic",
  story: "user story",
};

const other = (side) => (side === "left" ? "right" : "left");

const same = (one, two) => JSON.stringify(one ?? null) === JSON.stringify(two ?? null);

const isEmpty = (object) => Object.keys(object).length === 0;

/**
 * @template T
 * @param {(side: "left"|"right") => T} work
 * @returns {{left: T, right: T}}
 */
const perSide = (work) => ({ left: work("left"), right: work("right") });

/** Names a project beyond its slug, which another project can get. The way an application writes a time can change. */
const placeOf = (id, created) => `${id} ${Math.floor(Date.parse(created) / 1000)}`;

/** OpenProject answers the same for a deleted work package and for one in a project its reader cannot see. */
const goneFrom = (kind, side) =>
  side === "left" && kind !== "sprint"
    ? `deleted in ${SIDES[side]}, or moved to a project the sync cannot see`
    : `deleted in ${SIDES[side]}`;

module.exports = { BOTH, KINDS, LABELS, REFERENCES, SIDES, goneFrom, isEmpty, other, perSide, placeOf, same };
