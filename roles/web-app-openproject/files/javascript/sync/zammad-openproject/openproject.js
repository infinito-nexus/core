"use strict";

const PAGE = 100;

const addressOf = (entry) => entry._links.self.href;

/**
 * The part of OpenProject this sync uses.
 *
 * @param {{PublicError: typeof Error, request: Function}} helpers
 * @param {{url: string, token: string}} settings
 */
function openproject({ PublicError, request }, { url, token }) {
  const headers = { Authorization: `Basic ${Buffer.from(`apikey:${token}`).toString("base64")}` };
  const ask = async (path, options = {}) => (await request(`${url}/api/v3/${path}`, { headers, ...options })).json;
  const all = async (path) => (await ask(path))._embedded.elements;
  const search = (path, filters, more = {}) => all(`${path}?${new URLSearchParams({ pageSize: PAGE, filters: JSON.stringify(filters), ...more })}`);

  async function project(name, type) {
    const { id, public: open } = await ask(`projects/${name}`);
    const kind = (await all(`projects/${id}/types`)).find((entry) => entry.name === type);
    if (!kind) {
      throw new PublicError(`The project ${name} of OpenProject has no type ${type}`);
    }
    return { id, name, public: open, type: addressOf(kind) };
  }

  const priorities = async () => Object.fromEntries((await all("priorities")).map((entry) => [entry.name, addressOf(entry)]));

  /**
   * Asks for everything this account made, because OpenProject refuses a list of ids as soon as one of them is gone.
   *
   * @returns {Promise<Map<string, boolean>>} whether a work package is closed; one that is gone has no entry
   */
  async function closed() {
    const ending = new Set((await all("statuses")).filter((status) => status.isClosed).map(addressOf));
    const mine = [{ author: { operator: "=", values: ["me"] } }, { status: { operator: "*", values: [] } }];
    const found = new Map();
    for (let offset = 1; ; offset += 1) {
      const entries = await search("work_packages", mine, { offset, sortBy: JSON.stringify([["id", "asc"]]) });
      entries.forEach((entry) => found.set(String(entry.id), ending.has(entry._links.status.href)));
      if (entries.length < PAGE) {
        return found;
      }
    }
  }

  /** @returns {Promise<string|undefined>} the id of the work package whose description holds the text */
  async function find(projectId, text) {
    const entries = await search(`projects/${projectId}/work_packages`, [{ description: { operator: "~", values: [text] } }]);
    const match = entries.find((entry) => entry.description.raw.includes(text));
    return match && String(match.id);
  }

  async function create({ id, type }, { subject, description, priority }) {
    const _links = { type: { href: type }, ...(priority ? { priority: { href: priority } } : {}) };
    const made = await ask(`projects/${id}/work_packages`, { method: "POST", json: { subject, description: { raw: description }, _links } });
    return String(made.id);
  }

  return { closed, create, find, priorities, project };
}

module.exports = { openproject };
