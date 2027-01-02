const { expect } = require("@playwright/test");

const { base, withAdminSession } = require("./_shared");
const { resolveTimeout } = require("./timeouts");

const SYNC_WAIT = 180_000;
const CLEAN_UP_WAIT = 60_000;

/**
 * Send one request from the page of an application, as its own scripts do.
 *
 * @param {import('@playwright/test').Page} page signed-in page of the application
 * @param {string} method
 * @param {string} path below the address of the application
 * @param {object} [body]
 * @returns {Promise<{status: number, json: object|null}>}
 */
async function ask(page, method, path, body) {
  return page.evaluate(
    async (request) => {
      const token = window.localStorage.getItem("token");
      const response = await fetch(request.path, {
        method: request.method,
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${JSON.parse(token)}` } : {}) },
        body: request.body && JSON.stringify(request.body),
      });
      return { status: response.status, json: await response.json().catch(() => null) };
    },
    { method, path, body },
  );
}

/**
 * Send one request like `ask` and fail the test when the application refuses it.
 *
 * @param {import('@playwright/test').Page} page
 * @param {string} method
 * @param {string} path
 * @param {object} [body]
 */
async function send(page, method, path, body) {
  const { status, json } = await ask(page, method, path, body);
  expect(status, `${method} ${path}`).toBeLessThan(300);
  return json;
}

/**
 * Delete entries of an application; one that is gone already counts as deleted.
 *
 * @param {import('@playwright/test').Page} page signed-in page of the application
 * @param {string[]} paths
 */
async function removeAll(page, paths) {
  const refused = [];
  for (const path of paths) {
    const { status } = await ask(page, "DELETE", path);
    if (status >= 300 && status !== 404) refused.push(`DELETE ${path}: HTTP ${status}`);
  }
  if (refused.length > 0) throw new Error(refused.join(", "));
}

/**
 * Run one clean-up in a bounded time and only log its failure.
 *
 * @param {string} what is cleaned up
 * @param {() => Promise<void>} work
 */
async function cleanUp(what, work) {
  let timer;
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("it took too long")), resolveTimeout(CLEAN_UP_WAIT));
  });
  try {
    await Promise.race([work(), deadline]);
  } catch (error) {
    console.warn(`cleaning up ${what} failed: ${error.message}`);
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Ask until an application shows an entry, because the sync runs beside the test.
 *
 * @param {() => Promise<object[]>} list
 * @param {(entry: object) => boolean} wanted
 * @param {string} message
 */
async function arrives(list, wanted, message) {
  let found;
  await expect
    .poll(
      async () => {
        found = (await list()).find(wanted);
        return Boolean(found);
      },
      { timeout: resolveTimeout(SYNC_WAIT), intervals: [resolveTimeout(5_000)], message },
    )
    .toBe(true);
  return found;
}

/**
 * Sign in to OpenProject and open one project.
 *
 * @param {import('@playwright/test').Page} page
 * @param {string} project its identifier
 * @param {(openproject: object) => Promise<void>} work
 */
async function withProject(page, project, work) {
  await withAdminSession(page, async (left) => {
    const elements = async (path) => (await send(left, "GET", path))._embedded.elements;
    const statuses = await elements("/api/v3/statuses");
    const items = () => elements(`/api/v3/projects/${project}/work_packages?filters=%5B%5D&pageSize=200`);
    await work({
      page: left,
      elements,
      items,
      clear: (wanted) =>
        cleanUp("the work packages", async () =>
          removeAll(left, (await items()).filter(wanted).map(({ id }) => `/api/v3/work_packages/${id}`)),
        ),
      item: (id) => send(left, "GET", `/api/v3/work_packages/${id}`),
      change: (id, lockVersion, fields) => send(left, "PATCH", `/api/v3/work_packages/${id}`, { lockVersion, ...fields }),
      status: (name) => ({ _links: { status: statuses.find((status) => status.name === name)._links.self } }),
      addressOf: (id) => `${base}/work_packages/${id}`,
    });
  });
}

module.exports = { SYNC_WAIT, arrives, cleanUp, removeAll, send, withProject };
