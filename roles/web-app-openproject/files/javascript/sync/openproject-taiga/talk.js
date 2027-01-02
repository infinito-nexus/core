"use strict";

const { BOTH, SIDES, other, perSide } = require("./kinds");

const MARKS = { comments: /\]\(\S+#comment-([\w-]+)\)$/, files: /\(file ([\w-]+)\)$/ };
const MEGABYTE = 1024 * 1024;

const plain = (text) => text.replaceAll("\r\n", "\n").trim();

const commentCopy = (from, { url }, { id, text, writer }) =>
  `**${writer}** in ${SIDES[from]}:\n\n${plain(text)}\n\n[Original](${url}#comment-${id})`;

const fileCopy = (from, { id, writer }) => `${writer} in ${SIDES[from]} (file ${id})`;

/**
 * Finds the copies of one side on the other one. A copy ends with the id of what it was copied from.
 *
 * @param {object} link
 * @param {"left"|"right"} from the side of the originals
 * @param {"comments"|"files"} thing
 * @returns {{id: string, origin?: object, copy?: object, before: boolean}[]} before: it was copied at some time
 */
function couples({ talk, known }, from, thing) {
  const copies = talk[other(from)][thing]
    .filter(({ mine }) => mine)
    .map((entry) => [MARKS[thing].exec(plain(entry.text))?.[1], entry])
    .filter(([id]) => id);
  const present = new Map(copies.filter(([, { deleted }]) => !deleted));
  const origins = new Map(talk[from][thing].filter(({ mine, deleted }) => !mine && !deleted).map((entry) => [entry.id, entry]));
  const before = new Set([...(known.copied?.[from]?.[thing] ?? []), ...copies.map(([id]) => id)]);
  return [...new Set([...origins.keys(), ...present.keys()])].map((id) => ({
    id,
    origin: origins.get(id),
    copy: present.get(id),
    before: before.has(id),
  }));
}

/** @returns {object} per side and thing the ids that have or had a copy */
const copied = (link) =>
  perSide((from) =>
    Object.fromEntries(
      Object.keys(MARKS).map((thing) => {
        const ids = couples(link, from, thing).filter(({ before }) => before).map(({ id }) => id);
        return [thing, [...new Set([...(link.known.copied?.[from]?.[thing] ?? []), ...ids])]];
      }),
    ),
  );

function commentSteps(link, from) {
  const to = other(from);
  const mark = `*Deleted in ${SIDES[from]}.*\n\n`;
  return couples(link, from, "comments").flatMap(({ id, origin, copy, before }) => {
    const step = { key: `comment ${from} ${id}`, to };
    if (!origin) {
      return copy.text.startsWith(mark) ? [] : [{ ...step, do: "mark the copy of", copy: copy.id, text: mark + copy.text }];
    }
    const text = commentCopy(from, link.item[from], origin);
    if (copy) {
      return plain(copy.text) === text ? [] : [{ ...step, do: "change the copy of", copy: copy.id, text }];
    }
    const lost = `A copy of a comment was deleted in ${SIDES[to]}: ${link.item[from].url}#comment-${id}`;
    return before ? [{ ...step, do: "note the deleted copy of", to: from, text: lost }] : [{ ...step, do: "copy", text }];
  });
}

function fileSteps(link, from, megabytes) {
  const to = other(from);
  return couples(link, from, "files").flatMap(({ id, origin, copy, before }) => {
    const step = { key: `file ${from} ${id}` };
    const lost = (name, side) => `The file "${name}" (file ${id}) was deleted in ${SIDES[side]}.`;
    if (!origin) {
      return [{ ...step, do: "note the deletion of", to, text: lost(copy.name, from) }];
    }
    if (copy) {
      return [];
    }
    if (before) {
      return [{ ...step, do: "note the deleted copy of", to: from, text: lost(origin.name, to) }];
    }
    if (origin.size > megabytes * MEGABYTE) {
      return [{ ...step, do: `do not copy, because it is larger than ${megabytes} MB,`, dry_run: true }];
    }
    return [{ ...step, do: "copy", to, file: origin, text: fileCopy(from, origin) }];
  });
}

/**
 * @param {object} link a pair with the comments and files of both sides
 * @param {number} megabytes the largest file that is copied
 * @returns {object[]} what has to be written so that both sides show the same comments and files
 */
function talkSteps(link, megabytes) {
  if (!link.talk) {
    return [];
  }
  const said = ({ to, copy, file, text }) =>
    !copy && !file && to && link.talk[to].comments.some((entry) => entry.mine && plain(entry.text) === text);
  return BOTH.flatMap((from) => [...commentSteps(link, from), ...fileSteps(link, from, megabytes)]).filter((step) => !said(step));
}

module.exports = { copied, talkSteps };
