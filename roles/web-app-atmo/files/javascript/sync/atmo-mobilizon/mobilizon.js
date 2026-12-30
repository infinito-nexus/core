"use strict";

const PAGE_SIZE = 100;
const INVALID = 422;

const TYPES = {
  title: "String!",
  description: "String!",
  beginsOn: "DateTime!",
  endsOn: "DateTime",
  status: "EventStatus",
  visibility: "EventVisibility",
  draft: "Boolean",
  onlineAddress: "String",
  physicalAddress: "AddressInput",
};
const declared = (types) => Object.entries(types).map(([name, type]) => `$${name}: ${type}`).join(", ");
const passed = (types) => Object.keys(types).map((name) => `${name}: $${name}`).join(", ");
const mutation = (name, types) => `mutation(${declared(types)}) { ${name}(${passed(types)}) { id } }`;

const LOGIN = "mutation($email: String!, $password: String!) { login(email: $email, password: $password) { accessToken } }";
const PROFILE = "{ loggedPerson { id } }";
const EVENTS = "query($page: Int, $limit: Int) { loggedPerson { organizedEvents(page: $page, limit: $limit) { total elements { id description } } } }";
const CREATE = mutation("createEvent", { organizerActorId: "ID!", ...TYPES });
const UPDATE = mutation("updateEvent", { eventId: "ID!", ...TYPES });
const REMOVE = mutation("deleteEvent", { eventId: "ID!" });

const sentence = ({ field, message }) => [field, [message].flat().join(", ")].filter(Boolean).join(" ");

/**
 * Signs in to Mobilizon.
 * @param {object} helpers of the engine
 * @param {{mobilizon_url: string, email: string, password: string}} settings
 */
async function mobilizon({ PublicError, request }, { mobilizon_url: url, email, password }) {
  let own;

  async function post(headers, query, variables) {
    const { json } = await request(`${url}/api`, { method: "POST", headers, json: { query, variables } });
    if (json?.errors?.length > 0) {
      const error = new PublicError(`Mobilizon answered: ${json.errors.map(sentence).join("; ")}`);
      throw Object.assign(error, { invalid: json.errors.every(({ status_code: status }) => status === INVALID) });
    }
    return json.data;
  }

  const { login } = await post({}, LOGIN, { email, password });
  const call = (query, variables) => post({ Authorization: `Bearer ${login.accessToken}` }, query, variables);
  const organizerActorId = (await call(PROFILE)).loggedPerson.id;

  /** @returns {Promise<Map<string, string|null>>} the description of every event of the profile by its id */
  async function events() {
    const found = new Map();
    let page = 0;
    let left;
    do {
      page += 1;
      const { total, elements } = (await call(EVENTS, { page, limit: PAGE_SIZE })).loggedPerson.organizedEvents;
      elements.forEach(({ id, description }) => found.set(String(id), description));
      left = elements.length > 0 && page * PAGE_SIZE < total;
    } while (left);
    return found;
  }

  /** The text of the error follows the language of the account, so the list of its events decides. */
  async function unlessGone(id, work) {
    try {
      await work();
      return true;
    } catch (error) {
      if (error.invalid || (await events()).has(id)) {
        throw error;
      }
      return false;
    }
  }

  return {
    /** @returns {Promise<Map<string, string|null>>} as `events`, read once per sign-in */
    known: () => (own ??= events()),
    create: async (event) => String((await call(CREATE, { ...event, organizerActorId })).createEvent.id),
    /** @returns {Promise<boolean>} false when the event is gone */
    update: (id, event) => unlessGone(id, () => call(UPDATE, { ...event, eventId: id })),
    /** @returns {Promise<boolean>} false when the event was gone already */
    remove: (id) => unlessGone(id, () => call(REMOVE, { eventId: id })),
  };
}

module.exports = { mobilizon };
