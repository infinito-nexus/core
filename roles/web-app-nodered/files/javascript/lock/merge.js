"use strict";

const HOLDERS = ["tab", "subflow"];

function stable(value) {
  if (Array.isArray(value)) {
    return value.map(stable);
  }
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.keys(value)
        .filter((key) => key !== "credentials")
        .sort()
        .map((key) => [key, stable(value[key])]),
    );
  }
  return value;
}

/**
 * @param {object[]} flows nodes as the admin API gives them
 * @returns {Map<string, {name: string, nodes: object[], text: string}>} per tab, subflow and shared node all that belongs to it;
 *   a node whose tab does not exist stands alone, because Node-RED runs it all the same, and one that bears the id of another belongs to it
 */
function units(flows) {
  const holders = new Set(flows.filter(({ type }) => HOLDERS.includes(type)).map(({ id }) => id));
  const owns = (node) => HOLDERS.includes(node.type) || !holders.has(node.z);
  const found = new Map();
  for (const node of flows.filter(owns)) {
    if (!found.has(node.id)) {
      found.set(node.id, { name: node.label || node.name || node.type, nodes: [] });
    }
    found.get(node.id).nodes.push(node);
  }
  for (const node of flows.filter((candidate) => !owns(candidate))) {
    found.get(node.z)?.nodes.push(node);
  }
  for (const unit of found.values()) {
    const [owner, ...members] = unit.nodes;
    members.sort((left, right) => (left.id < right.id ? -1 : 1));
    unit.text = JSON.stringify(stable([owner, ...members]));
  }
  return found;
}

/**
 * @param {object} options
 * @param {object[]} options.reviewed the flows of the repository
 * @param {object[]} options.base the reviewed flows of the deploy before, empty on the first one
 * @param {object[]|null} [options.coming] the reviewed flows of a deploy that broke off, which Node-RED may run already
 * @param {object[]} options.current the flows Node-RED runs
 * @param {boolean} options.open whether a changed flow stays; one the repository gave up goes all the same
 * @returns {{flows: object[], lost: string[], differing: string[]}}
 *   what a person changed since the last deploy. lost: it does not stay; differing: it stays unlike the reviewed flows
 */
function merge({ reviewed, base, coming = null, current, open }) {
  const [wanted, before, now] = [reviewed, base, current].map(units);
  const ours = coming ? [before, wanted, units(coming)] : [before, wanted];
  const flows = [];
  const lost = [];
  const differing = [];
  for (const id of new Set([...wanted.keys(), ...now.keys(), ...before.keys()])) {
    const touched = ours.every((side) => side.get(id)?.text !== now.get(id)?.text);
    const stays = touched && open && (wanted.has(id) || !before.has(id));
    if (touched) {
      const { name } = now.get(id) ?? before.get(id) ?? wanted.get(id);
      (stays ? differing : lost).push(name);
    }
    flows.push(...((stays ? now : wanted).get(id)?.nodes ?? []));
  }
  return { flows, lost: lost.sort(), differing: differing.sort() };
}

/** @returns {boolean} whether both hold the same tabs, subflows and nodes, whatever their order */
function equal(left, right) {
  const [a, b] = [left, right].map(units);
  return a.size === b.size && [...a].every(([id, unit]) => b.get(id)?.text === unit.text);
}

module.exports = { equal, merge };
