"use strict";

const { plain } = require("./table");

const PAGE = 50;
const MOST = 2000;

/**
 * The part of the Forms app of Nextcloud this sync uses.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, account: string, token: string}} settings
 */
function forms({ request }, { url, account, token }) {
  const headers = {
    Accept: "application/json",
    Authorization: `Basic ${Buffer.from(`${account}:${token}`).toString("base64")}`,
    "OCS-APIRequest": "true",
  };
  const ask = async (path) => (await request(`${url}/ocs/v2.php/apps/forms/api/v3/forms${path}`, { headers })).json.ocs.data;

  /** @returns {Promise<{id: number, hash: string, title: string}[]>} the forms their owners share with the account */
  const shared = () => ask("?type=shared");

  /** @returns {Promise<object>} the form with its description and its questions */
  const read = (id) => ask(`/${id}`);

  /**
   * Everybody can share a form of any title with the account, so only the owner Nextcloud names decides.
   *
   * @param {{id: number, hash: string, title: string}[]} offered
   * @param {{owner: string, title: string}} wanted
   * @param {string|undefined} known the hash of the form of the last run, asked for first
   * @returns {Promise<object|undefined>} the form with its questions
   */
  async function pick(offered, { owner, title }, known) {
    const named = offered
      .filter((form) => plain(form.title) === plain(title))
      .sort((one, two) => (two.hash === known) - (one.hash === known) || one.id - two.id);
    for (const { id } of named) {
      const form = await read(id);
      if (form.ownerId === owner) {
        return form;
      }
    }
    return undefined;
  }

  /**
   * Forms lists the newest answers first, by the time they were given or last edited, and may return fewer than asked for.
   *
   * @param {number} id
   * @param {number} from seconds; older answers are left out
   * @returns {Promise<object[]|undefined>} the answers, the oldest first, or nothing when there are more than one run should read
   */
  async function answers(id, from) {
    const found = new Map();
    let page;
    let asked = 0;
    do {
      page = (await ask(`/${id}/submissions?limit=${PAGE}&offset=${asked}`)).submissions;
      page.filter(({ timestamp }) => timestamp >= from).forEach((answer) => found.set(answer.id, answer));
      asked += page.length;
    } while (page.length > 0 && page.every(({ timestamp }) => timestamp >= from) && asked <= MOST);
    return found.size > MOST ? undefined : [...found.values()].sort((one, two) => one.timestamp - two.timestamp || one.id - two.id);
  }

  const linkTo = ({ hash }) => `${url}/apps/forms/${hash}/results`;

  return { answers, linkTo, pick, read, shared };
}

module.exports = { forms };
