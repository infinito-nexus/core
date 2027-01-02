"use strict";

const { BOTH, KINDS, LABELS, REFERENCES, SIDES, goneFrom, isEmpty, other, perSide, same } = require("./kinds");
const { talkSteps } = require("./talk");
const { translated } = require("./words");

const later = (times) => (Date.parse(times.right) > Date.parse(times.left) ? "right" : "left");

const waits = (project, field, side, value) => REFERENCES.includes(field) && !project.pairs[field][side].has(value);

/**
 * Compares both sides of a pair with what they last agreed on.
 *
 * @param {object} project
 * @param {{kind: string, item: {left: object, right: object}, known: object, times: Record<string, {left: string, right: string}>}} link
 * @returns {{write: object, learn: object, lost: object[], missing: object[], unsettled: string[]}}
 *   unsettled: fields both sides changed while the times of the changes are not known yet
 */
function compare(project, { kind, item, known, times }) {
  const result = { write: perSide(() => ({})), learn: perSide(() => ({})), lost: [], missing: [], unsettled: [] };
  for (const field of KINDS[kind].fields) {
    const value = perSide((side) => item[side][field] ?? null);
    const words = perSide((side) => translated(project, kind, field, side, value[side]));
    const changed = BOTH.filter((side) => known[side]?.[field] === undefined || !same(value[side], known[side][field]));
    if (changed.length === 0) {
      continue;
    }
    if (BOTH.some((side) => words[side] !== undefined && same(words[side], value[other(side)]))) {
      BOTH.forEach((side) => Object.assign(result.learn[side], { [field]: value[side] }));
      continue;
    }
    if (changed.length === 2 && !times[field]) {
      result.unsettled.push(field);
      continue;
    }
    const winner = changed.length === 1 ? changed[0] : later(times[field]);
    const loser = other(winner);
    if (words[winner] === undefined) {
      if (!waits(project, field, winner, value[winner])) {
        result.missing.push({ field, side: winner, value: value[winner] });
      }
      continue;
    }
    result.write[loser][field] = words[winner];
    result.learn[winner][field] = value[winner];
    if (changed.length === 2) {
      result.lost.push({ field, side: loser, value: value[loser] });
    }
  }
  return result;
}

const name = (kind, side, item) => `${kind} ${item.label} of ${SIDES[side]}`;

const labels = (fields) => Object.keys(fields).map((field) => LABELS[field]).join(", ");

function hint(project, kind, side, item, field, value) {
  const quoted = value === null ? "(empty)" : `"${value}"`;
  return {
    key: `hint ${kind} ${side} ${item.id} ${field}`,
    revision: "",
    dry_run: true,
    text: `Project ${project.key}: the ${LABELS[field]} ${quoted} of ${name(kind, side, item)} has no counterpart in ${SIDES[other(side)]}`,
  };
}

function talkActions(project, link) {
  const { kind, item } = link;
  return talkSteps(link, project.megabytes).map((step) => {
    const [thing, from, id] = step.key.split(" ");
    return {
      key: `${step.key} of ${kind} ${item.left.id}`,
      revision: `${item.left.stamp}/${item.right.stamp}`,
      text: `Project ${project.key}: ${step.do} ${thing} ${id} of ${name(kind, from, item[from])}`,
      ...(step.dry_run ? { dry_run: true } : {}),
      do: "talk",
      project,
      link,
      step,
    };
  });
}

function linkActions(project, link) {
  const { kind, item } = link;
  const found = compare(project, link);
  const rest = [
    ...found.missing.map(({ field, side, value }) => hint(project, kind, side, item[side], field, value)),
    ...talkActions(project, link),
  ];
  const changes = BOTH.filter((side) => !isEmpty(found.write[side])).map(
    (side) => `change ${labels(found.write[side])} of ${name(kind, side, item[side])}`,
  );
  if (link.joined) {
    changes.unshift(`join ${name(kind, "left", item.left)} with ${name(kind, "right", item.right)}`);
  }
  if (changes.length === 0) {
    return rest;
  }
  const action = {
    key: `${kind} ${item.left.id} ${item.right.id}`,
    revision: `${item.left.stamp}/${item.right.stamp}`,
    text: `Project ${project.key}: ${changes.join("; ")}`,
    do: "link",
    project,
    link,
    found,
  };
  return [action, ...rest];
}

/** @returns {object} the fields of an item the other side has words for */
function fieldsOf(project, kind, from, item) {
  const words = KINDS[kind].fields.map((field) => [field, translated(project, kind, field, from, item[field] ?? null)]);
  return Object.fromEntries(words.filter(([, value]) => value !== undefined && value !== null));
}

function createActions(project, kind, from, item) {
  const absent = KINDS[kind].required.filter((field) => !item[field]);
  if (absent.length > 0) {
    return absent.map((field) => hint(project, kind, from, item, field, null));
  }
  const action = {
    key: `${kind} ${from} ${item.id}`,
    revision: item.stamp,
    text: `Project ${project.key}: create ${name(kind, from, item)} in ${SIDES[other(from)]}`,
    do: "create",
    project,
    kind,
    from,
    item,
  };
  return [action];
}

const closeAction = (project, { kind, gone, item, pair }) => ({
  key: `gone ${kind} ${pair.left} ${pair.right}`,
  revision: item.stamp,
  text: `Project ${project.key}: close ${name(kind, other(gone), item)}, because its counterpart was ${goneFrom(kind, gone)}`,
  do: "close",
  project,
  kind,
  gone,
  item,
  pair,
});

const strayHint = (project, { kind, gone, item }) => ({
  key: `stray ${kind} ${item.id}`,
  revision: "",
  dry_run: true,
  text: `Project ${project.key}: ${name(kind, other(gone), item)} is not synced any more, because its counterpart in ${SIDES[gone]} left the project or is no ${kind} now`,
});

const unsureHint = (project, { kind, side, source, copies }) => ({
  key: `unsure ${kind} ${side} ${source.id}`,
  revision: "",
  dry_run: true,
  text:
    `Project ${project.key}: ${name(kind, side, source)} waits, because a run broke off while it was copied and its copy has another title now. ` +
    `It may be ${copies.map((copy) => name(kind, other(side), copy)).join(" or ")}. ` +
    `Give it the title again that ${name(kind, side, source)} had when it was copied, or delete it.`,
});

const offHint = (project, { kind, side }) => ({
  key: `off ${project.key} ${kind}`,
  revision: "",
  dry_run: true,
  text: `Project ${project.key}: the kind ${kind} is not synced, because it is switched off in ${SIDES[side]}`,
});

function kindActions(project, kind) {
  const of = (list) => list.filter((entry) => entry.kind === kind);
  const actions = [
    ...of(project.off).map((entry) => offHint(project, entry)),
    ...of(project.links).flatMap((link) => linkActions(project, link)),
    ...of(project.strays).map((entry) => strayHint(project, entry)),
    ...of(project.unsure).map((entry) => unsureHint(project, entry)),
    ...BOTH.flatMap((side) => (project.single[kind]?.[side] ?? []).flatMap((item) => createActions(project, kind, side, item))),
  ];
  return project.waiting.includes(kind) ? actions.map((action) => ({ ...action, dry_run: true })) : actions;
}

/**
 * @param {{projects: object[]}} snapshot what `read` returned
 * @returns {object[]} the actions, in the order they have to be carried out; closing comes last,
 *   because Taiga reopens a sprint whenever a story leaves it
 */
function plan({ projects }) {
  return projects.flatMap((project) => {
    if (project.error) {
      return [{ key: `project ${project.key}`, revision: "", text: `Project ${project.key} cannot be read`, do: "fail", error: project.error }];
    }
    if (project.refused) {
      const text = `Project ${project.key} is not synced: ${project.refused}`;
      return [{ key: `access ${project.key}`, revision: project.refused, text, do: "refuse" }];
    }
    return [...Object.keys(KINDS).flatMap((kind) => kindActions(project, kind)), ...project.gone.map((entry) => closeAction(project, entry))];
  });
}

module.exports = { compare, fieldsOf, plan };
