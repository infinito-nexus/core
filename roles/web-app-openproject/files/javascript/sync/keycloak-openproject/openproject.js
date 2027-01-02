"use strict";

const PAGE = 100;

const is = (...values) => ({ operator: "=", values: values.map(String) });
const NEWEST_FIRST = JSON.stringify([["id", "desc"]]);

/**
 * The part of OpenProject this sync uses.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, token: string}} settings
 */
function openproject({ request }, { url, token }) {
  const headers = { Authorization: `Basic ${Buffer.from(`apikey:${token}`).toString("base64")}` };
  const ask = async (path, options = {}) => (await request(`${url}/api/v3/${path}`, { headers, ...options })).json;
  const search = async (path, filters, order = {}) => {
    const query = new URLSearchParams({ pageSize: PAGE, filters: JSON.stringify(filters), ...order });
    return (await ask(`${path}?${query}`))._embedded.elements;
  };

  /** @returns {Promise<string|null>} why more people than the group could read a list, or why the group could not */
  async function objection(id, open, name, group, me) {
    if (open) {
      return `Everybody can read the project ${name}`;
    }
    const groups = await search("principals", [{ member: is(id) }, { type: is("Group") }]);
    const own = groups.find((entry) => entry.name === group);
    if (!own) {
      return `The group ${group} is no member of the project ${name}`;
    }
    const allowed = [`/api/v3/groups/${own.id}`, `/api/v3/users/${me}`];
    const others = await search("memberships", [{ project: is(id) }, { group: { operator: "!", values: [String(own.id)] } }]);
    const strangers = others.filter(({ _links }) => !allowed.includes(_links.principal.href));
    return strangers.length > 0 ? `The project ${name} has members that do not belong to the group ${group}` : null;
  }

  /** @returns {Promise<{id: number, type: string, me: number, problem: string|null}>} the project the lists go to */
  async function project(name, group, type) {
    const { id, public: open } = await ask(`projects/${name}`);
    const { id: me } = await ask("users/me");
    const kind = (await ask(`projects/${id}/types`))._embedded.elements.find((entry) => entry.name === type);
    const problem = kind ? await objection(id, open, name, group, me) : `The project ${name} has no type ${type}`;
    return { id, type: kind?._links.self.href, me, problem };
  }

  async function add({ id, type }, subject, parent) {
    const _links = { type: { href: type }, ...(parent ? { parent: { href: `/api/v3/work_packages/${parent}` } } : {}) };
    return ask(`projects/${id}/work_packages`, { method: "POST", json: { subject, _links } });
  }

  /**
   * Goes on with the open list of the same title, so that a run that was interrupted leaves no second one.
   *
   * @returns {Promise<{id: string, made: boolean}>} the work package above the tasks, and whether it is a new one
   */
  async function list(target, title, tasks) {
    const inside = `projects/${target.id}/work_packages`;
    const same = [{ status: { operator: "o", values: [] } }, { author: is(target.me) }, { subject: { operator: "~", values: [title] } }];
    const found = (await search(inside, same, { sortBy: NEWEST_FIRST })).find(({ subject }) => subject === title);
    const { id } = found ?? (await add(target, title));
    const children = found ? await search(inside, [{ status: { operator: "*", values: [] } }, { parent: is(id) }]) : [];
    const there = children.map(({ subject }) => subject);
    for (const task of tasks.filter((subject) => !there.includes(subject))) {
      await add(target, task, id);
    }
    return { id: String(id), made: !found };
  }

  return { list, project };
}

module.exports = { openproject };
