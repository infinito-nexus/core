"use strict";

const { BOTH, SIDES, other, perSide } = require("./kinds");

const list = (ids) => ids.sort((one, two) => one - two).join(", ");

/**
 * @param {Record<"left"|"right", {private: boolean, readers: string[], limited: string[]}>} project
 *   readers: ids of the people who may read it; limited: those of them who may not read all of it
 * @param {{public: boolean}} entry of the settings; public confirms that everybody may read the project in both applications
 * @param {{left: Record<string, number>, right: Record<string, number>}} people id per username of the realm
 * @returns {string|null} why the project may not be synced
 */
function refusal(project, entry, people) {
  if (project.left.private !== project.right.private) {
    const closed = project.left.private ? "left" : "right";
    return `it is private in ${SIDES[closed]} and public in ${SIDES[other(closed)]}`;
  }
  if (!project.left.private) {
    return entry.public ? null : "everybody can read it, and its setting public does not confirm that";
  }
  const names = perSide((side) => new Map(Object.entries(people[side]).map(([name, id]) => [String(id), name])));
  const readers = perSide((side) => new Set(project[side].readers.map((id) => names[side].get(id)).filter(Boolean)));
  const reasons = BOTH.flatMap((side) => {
    const { limited } = project[side];
    const unknown = project[side].readers.filter((id) => !names[side].has(id));
    const alone = project[side].readers.filter((id) => names[side].has(id) && !readers[other(side)].has(names[side].get(id)));
    return [
      ...(unknown.length ? [`no Keycloak identity is known for the members ${list(unknown)} of ${SIDES[side]}`] : []),
      ...(alone.length ? [`the members ${list(alone)} of ${SIDES[side]} cannot read it in ${SIDES[other(side)]}`] : []),
      ...(limited.length ? [`the role of the members ${list(limited)} of ${SIDES[side]} does not show them all of it`] : []),
    ];
  });
  return reasons.length ? `it is private and ${reasons.join("; ")}` : null;
}

module.exports = { refusal };
