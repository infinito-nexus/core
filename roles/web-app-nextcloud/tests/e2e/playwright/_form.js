const { expect } = require("@playwright/test");

const { gotoOnion } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const SHARE = { person: 0, link: 3 };

/**
 * Args:
 *   page: a page of Nextcloud in which the owner of the form has signed in.
 *   base: the address of Nextcloud.
 * Returns:
 *   make: builds a form out of the settings of a sync, shares it with the account of the sync and with everybody who has the link.
 *   clear: deletes every form of the person with that title.
 */
function formsOf(page, base) {
  const send = async (method, path, body) => {
    const { status, json } = await page.evaluate(
      async (request) => {
        const response = await fetch(request.url, {
          method: request.method,
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
            "OCS-APIRequest": "true",
            requesttoken: window.OC.requestToken,
          },
          body: request.body && JSON.stringify(request.body),
        });
        return { status: response.status, json: await response.json() };
      },
      { url: new URL(`ocs/v2.php/apps/forms/api/v3/forms${path}`, base).toString(), method, body },
    );
    expect(status, `${method} ${path} of the Forms app`).toBeLessThan(300);
    return json.ocs.data;
  };

  async function clear(title) {
    const own = await send("GET", "?type=owned");
    for (const { id } of own.filter((form) => form.title === title)) {
      await send("DELETE", `/${id}`);
    }
  }

  async function make({ owner, title, notice, fields }, account) {
    await clear(title);
    const { id, ownerId } = await send("POST", "");
    expect(ownerId, "the account that owns the form is the one the settings of the sync name").toBe(owner);
    await send("PATCH", `/${id}`, { keyValuePairs: { title, description: `We read every answer. ${notice}` } });
    const questions = [...new Set(Object.values(fields).flat())];
    for (const text of questions) {
      await send("POST", `/${id}/questions`, { type: "short", text });
    }
    await send("POST", `/${id}/shares`, { shareType: SHARE.person, shareWith: account, permissions: ["submit", "results"] });
    const { shareWith } = await send("POST", `/${id}/shares`, { shareType: SHARE.link, shareWith: "", permissions: ["submit"] });
    return { address: new URL(`apps/forms/s/${shareWith}`, base).toString(), questions };
  }

  return { clear, make };
}

/**
 * Lets a visitor without an account answer a form.
 *
 * Args:
 *   browser: the browser of the test.
 *   form: what make() returned.
 *   texts: the answer to each question, by the text of the question.
 */
async function answer(browser, { address, questions }, texts) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const page = await context.newPage();
  try {
    await gotoOnion(page, address);
    const lines = page.locator("form").getByRole("textbox");
    await expect(lines).toHaveCount(questions.length, { timeout: resolveTimeout(60_000) });
    for (const [position, question] of questions.entries()) {
      await lines.nth(position).fill(texts[question]);
    }
    await page.getByRole("button", { name: "Submit", exact: true }).click();
    await expect(page.locator("form")).toHaveCount(0, { timeout: resolveTimeout(60_000) });
  } finally {
    await context.close();
  }
}

module.exports = { answer, formsOf };
