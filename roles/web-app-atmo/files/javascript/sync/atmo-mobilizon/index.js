"use strict";

const { UnmappableError, escaped, eventUrl, linkedRecord, split, translate } = require("./mapping");
const { mobilizon } = require("./mobilizon");
const { pds } = require("./pds");

const EVENT = "event";
const REPOSITORY = "repository";
const ADDRESSES = ["pds_url", "appview_url", "mobilizon_url"];
const TEXTS = {
  create: (uri) => `Create an event for ${uri}`,
  update: (uri) => `Update the event of ${uri}`,
  remove: (uri) => `Delete the event of ${uri}, whose record is gone`,
};

/**
 * @param {Map<string, {id: string, cid: string}>} mirrored the events of one repository by the address of their record
 * @param {{uri: string, cid: string, value: object}[]} records of that repository
 * @returns {object[]} what Mobilizon has to change, the deletions last
 */
function compare(mirrored, records) {
  const present = new Set(records.map(({ uri }) => uri));
  return [
    ...records
      .filter(({ uri, cid }) => mirrored.get(uri)?.cid !== cid)
      .map(({ uri, cid, value }) => ({ do: mirrored.has(uri) ? "update" : "create", uri, cid, record: value, id: mirrored.get(uri)?.id })),
    ...[...mirrored].filter(([uri]) => !present.has(uri)).map(([uri, { id, cid }]) => ({ do: "remove", uri, cid, id })),
  ];
}

module.exports = (helpers) => {
  const { PublicError } = helpers;
  let holders;
  let repositories;
  let session;

  function check(settings) {
    const wrong = ADDRESSES.filter((name) => !/^https?:\/\//.test(settings[name] ?? ""));
    if (wrong.length > 0) {
      throw new PublicError(`No http(s) address: ${wrong.join(", ")}`);
    }
    if (!settings.email || !settings.password || !(settings.interval_seconds > 0)) {
      throw new PublicError("The account at Mobilizon and the interval are needed");
    }
  }

  function translated(change, { appview_url: appview }, log) {
    if (change.do === "remove") {
      return [change];
    }
    try {
      const { event, unmapped } = translate(change.record, change.uri, appview);
      if (unmapped.length > 0) {
        log(`${change.uri}: fields without a Mobilizon counterpart: ${unmapped.join(", ")}`);
      }
      return [{ ...change, event }];
    } catch (error) {
      if (!(error instanceof UnmappableError)) {
        throw error;
      }
      log(`${change.uri}: not mirrored: ${error.message}`);
      return [];
    }
  }

  async function read({ settings, state, now, log }) {
    const source = pds(helpers, settings.pds_url);
    const revisions = new Map((await state.pairs(REPOSITORY)).map(({ left, known }) => [left, known.rev]));
    const pairs = await state.pairs(EVENT);
    holders = new Map(pairs.map(({ left, right }) => [right, left]));
    repositories = (await source.repositories()).filter(({ did, rev, active }) => active !== false && revisions.get(did) !== rev);
    const changes = [];
    for (const { did } of repositories) {
      const mirrored = new Map(pairs.filter(({ left }) => split(left)[0] === did).map(({ left, right, known }) => [left, { id: right, cid: known.cid }]));
      changes.push(...compare(mirrored, await source.records(did)).flatMap((change) => translated(change, settings, log)));
    }
    session = changes.length > 0 && !settings.dry_run ? await mobilizon(helpers, settings) : null;
    return { changes, day: now().toISOString().slice(0, 10) };
  }

  const plan = ({ changes, day }) =>
    changes.map((change) => ({ ...change, key: change.uri, revision: `${change.do} ${change.cid} ${day}`, text: TEXTS[change.do](change.uri) }));

  /** @returns {Promise<string|undefined>} an event of the profile that shows this record and that no pair holds, as a run leaves it that breaks off */
  async function unpaired(uri, appview) {
    const link = escaped(eventUrl(appview, uri));
    return [...(await session.known())].find(([id, description]) => !holders.has(id) && linkedRecord(description) === link)?.[0];
  }

  /**
   * @param {string|undefined} id of an event
   * @param {string} uri of the record that holds it no longer; another record that got the same number since keeps it
   */
  function release(id, uri) {
    if (holders.get(id) === uri) {
      holders.delete(id);
    }
  }

  async function mirror({ uri, cid, id: mirrored, event }, { settings, state, log }) {
    const updated = async (id) => id && (await session.update(id, event)) && id;
    let id = holders.get(mirrored) === uri && (await updated(mirrored));
    if (!id) {
      if (mirrored) {
        log(`${uri}: mirrored event ${mirrored} is gone, creating it again`);
      }
      id = (await updated(await unpaired(uri, settings.appview_url))) || (await session.create(event));
    }
    const holder = holders.get(id);
    if (holder && holder !== uri) {
      await state.dropPair(EVENT, holder);
    }
    await state.savePair(EVENT, { left: uri, right: id, known: { cid } });
    release(mirrored, uri);
    holders.set(id, uri);
  }

  async function remove({ uri, id }, { state, log }) {
    if (holders.get(id) !== uri || !(await session.remove(id))) {
      log(`${uri}: mirrored event ${id} is already gone`);
    }
    await state.dropPair(EVENT, uri);
    release(id, uri);
  }

  async function apply(action, context) {
    try {
      await (action.do === "remove" ? remove : mirror)(action, context);
    } catch (error) {
      if (!error.invalid) {
        throw error;
      }
      context.log(`${action.uri}: not mirrored: ${error.message}`);
    }
  }

  async function settle(results, { state }) {
    const open = new Set([...results].filter(([, outcome]) => outcome !== "done").map(([uri]) => split(uri)[0]));
    for (const { did, rev } of repositories.filter((repository) => !open.has(repository.did))) {
      await state.savePair(REPOSITORY, { left: did, right: did, known: { rev } });
    }
  }

  return { apply, check, plan, read, settle };
};
