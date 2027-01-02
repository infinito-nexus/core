"use strict";

const { KINDS, REFERENCES, other } = require("./kinds");

const nameOf = (people, id) => Object.keys(people).find((name) => String(people[name]) === id);

function person(project, from, id) {
  const to = other(from);
  const found = String(project.people[to][nameOf(project.people[from], id)]);
  return project[to].members.includes(found) ? found : undefined;
}

function status(project, kind, from, value) {
  const to = other(from);
  const row = (project.statuses[kind] ?? []).find((entry) => entry[from] === value);
  const name = row ? row[to] : value;
  return project[to].statuses[kind].includes(name) ? name : undefined;
}

/** @returns {string|undefined} the counterpart, unless it takes no more items */
function reference(project, field, from, value) {
  const id = project.pairs[field][from].get(value);
  const target = project[other(from)].items[field]?.find((entry) => entry.id === id);
  return target?.closed ? undefined : id;
}

/**
 * @param {object} project the state of one project in both applications
 * @param {string} kind
 * @param {string} field
 * @param {"left"|"right"} from the side the value comes from
 * @param {string|null} value
 * @returns {string|null|undefined} the value in the words of the other side, undefined when it has none
 */
function translated(project, kind, field, from, value) {
  if (value === null) {
    return KINDS[kind].required.includes(field) ? undefined : null;
  }
  if (field === "status") {
    return status(project, kind, from, value);
  }
  if (field === "person") {
    return person(project, from, value);
  }
  return REFERENCES.includes(field) ? reference(project, field, from, value) : value;
}

/** @returns {string} the value as a person reads it */
function shown(project, field, side, value) {
  if (!value) {
    return "(empty)";
  }
  if (field === "person") {
    return nameOf(project.people[side], value) ?? value;
  }
  return REFERENCES.includes(field) ? (project[side].items[field]?.find(({ id }) => id === value)?.title ?? value) : value;
}

module.exports = { shown, translated };
