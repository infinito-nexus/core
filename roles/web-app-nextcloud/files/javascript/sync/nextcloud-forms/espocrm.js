"use strict";

const { address, letter } = require("./table");

const SAME_NAME_IS_NO_DUPLICATE = { "X-Skip-Duplicate-Check": "true" };

/** @returns {string|undefined} the number as EspoCRM stores it, which needs its country code */
function phone(value) {
  const digits = (value ?? "").replace(/[\s()/.-]/g, "");
  return /^\+\d{6,15}$/.test(digits) ? digits : undefined;
}

/**
 * Contacts in EspoCRM.
 *
 * @param {{request: Function}} helpers
 * @param {{url: string, token: string}} settings
 */
function espocrm({ request }, { url, token }) {
  const ask = async (path, options = {}) =>
    (await request(`${url}/api/v1/${path}`, { ...options, headers: { "X-Api-Key": token, ...options.headers } })).json;

  async function first(scope, type, attribute, value) {
    const query = new URLSearchParams({
      select: "id",
      orderBy: "createdAt",
      order: "asc",
      maxSize: 1,
      "where[0][type]": type,
      "where[0][attribute]": attribute,
      "where[0][value]": value,
    });
    return (await ask(`${scope}?${query}`)).list[0]?.id;
  }

  /** @returns {Promise<string|undefined>} the contact, or the post in the stream of one, that begins with the mark */
  async function find(mark) {
    const contact = await first("Contact", "startsWith", "description", `${mark}\n`);
    const note = contact ? undefined : await first("Note", "startsWith", "post", `${mark}\n`);
    return contact ? `contact ${contact}` : note && `post ${note}`;
  }

  /** A contact that has the mail address already is not changed, because anybody can write any address into a form. */
  async function write(action) {
    const { mark, values } = action;
    const text = `${mark}\n\n${letter(action)}`;
    const emailAddress = address(values.emailAddress);
    const known = emailAddress && (await first("Contact", "equals", "emailAddress", emailAddress));
    if (known) {
      const json = { type: "Post", parentType: "Contact", parentId: known, post: text };
      return `post ${(await ask("Note", { method: "POST", json })).id}`;
    }
    const names = { firstName: values.firstName, lastName: values.lastName || mark, description: text };
    const create = async (json) => (await ask("Contact", { method: "POST", headers: SAME_NAME_IS_NO_DUPLICATE, json })).id;
    try {
      return `contact ${await create({ ...names, emailAddress, phoneNumber: phone(values.phoneNumber) })}`;
    } catch (error) {
      if (error.status !== 400) {
        throw error;
      }
      return `contact ${await create(names)}`;
    }
  }

  return { find, write };
}

module.exports = {
  espocrm: {
    connect: espocrm,
    makes: "contact",
    needs: ["lastName", "emailAddress"],
    takes: ["firstName", "phoneNumber"],
    text: "description",
    extra: [],
    most: { line: 100, text: 20_000 },
  },
};
