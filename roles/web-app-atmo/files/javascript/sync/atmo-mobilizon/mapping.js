"use strict";

const COLLECTION = "community.lexicon.calendar.event";
const TOKEN = `${COLLECTION}#`;
const ONLINE = `${TOKEN}uri`;
const ADDRESS = "community.lexicon.location.address";
const PLACES = ["community.lexicon.location.geo", "community.lexicon.location.fsq"];

const DEFAULTS = { status: "scheduled", mode: "inperson" };
const STATUSES = {
  scheduled: "CONFIRMED",
  rescheduled: "CONFIRMED",
  planned: "TENTATIVE",
  postponed: "TENTATIVE",
  cancelled: "CANCELLED",
};
const MODES = ["inperson", "virtual", "hybrid"];
const MAPPED_FIELDS = ["$type", "name", "description", "startsAt", "endsAt", "status", "mode", "locations", "uris"];
const ADDRESS_FIELDS = {
  street: "street",
  locality: "locality",
  postalCode: "postalCode",
  region: "region",
  country: "country",
  name: "description",
};

const TIME = /^(\d{4})-(\d{2})-(\d{2})[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/i;
const NUMBER = /^\s*[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*$/i;
const MARKUP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;" };

class UnmappableError extends Error {}

const text = (value) => String(value ?? "").trim();
const escaped = (value) => value.replace(/[&<>"']/g, (sign) => MARKUP[sign]);
const objects = (value) => (Array.isArray(value) ? value.filter((item) => item && typeof item === "object") : []);

/** @returns {[string, string, string]} did, collection and key of an `at://` address */
function split(uri) {
  const parts = uri.startsWith("at://") ? uri.slice("at://".length).split("/") : [];
  if (parts.length !== 3 || !parts.every(Boolean)) {
    throw new UnmappableError(`${uri} is not an at://<did>/<collection>/<rkey> URI`);
  }
  return parts;
}

function token(record, field, known) {
  const value = record[field];
  if (value === undefined || value === null) {
    return DEFAULTS[field];
  }
  const name = String(value).startsWith(TOKEN) ? String(value).slice(TOKEN.length) : null;
  if (!known.includes(name)) {
    throw new UnmappableError(`${field} ${JSON.stringify(value)} is not a known ${COLLECTION} value`);
  }
  return name;
}

function time(value, field) {
  const given = typeof value === "string" ? value.trim() : "";
  if (!given) {
    throw new UnmappableError(`${field} is missing`);
  }
  const [, year, month, day, , , offset] = TIME.exec(given) ?? [];
  const inCalendar = new Date(Date.UTC(year, month - 1, day)).getUTCDate() === Number(day);
  if (!inCalendar || (offset && Number.isNaN(Date.parse(given)))) {
    throw new UnmappableError(`${field} ${JSON.stringify(value)} is not an ISO 8601 datetime`);
  }
  if (!offset) {
    throw new UnmappableError(`${field} ${JSON.stringify(value)} carries no UTC offset`);
  }
  return new Date(given).toISOString().replace(/\.\d+Z$/, "Z");
}

function first(locations, types, used) {
  const found = locations.find(({ $type }) => types.includes($type));
  if (found) {
    used.add(found);
  }
  return found;
}

function physicalAddress(locations, used) {
  const address = first(locations, [ADDRESS], used);
  const place = first(locations, PLACES, used);
  const result = {};
  for (const [source, target] of Object.entries(ADDRESS_FIELDS)) {
    if (text(address?.[source])) {
      result[target] = text(address[source]);
    }
  }
  if (place?.latitude && place.longitude) {
    if (![place.longitude, place.latitude].every((value) => NUMBER.test(value))) {
      throw new UnmappableError(`geo location ${JSON.stringify(place)} carries no numeric coordinates`);
    }
    result.geom = `${Number(place.longitude)};${Number(place.latitude)}`;
    if (!result.description && text(place.name)) {
      result.description = text(place.name);
    }
  }
  return Object.keys(result).length > 0 ? result : null;
}

const linkBlock = (address) => `<p><a href="${escaped(address)}">${escaped(address)}</a></p>`;

/** @returns {string} the address of the event on atmo */
function eventUrl(appview, uri) {
  const [did, , key] = split(uri);
  return `${appview}/p/${did}/e/${key}`;
}

function description(record, url) {
  const blocks = text(record.description)
    .split("\n\n")
    .map((block) => block.trim())
    .filter(Boolean)
    .map((block) => `<p>${escaped(block).replaceAll("\n", "<br>")}</p>`);
  const links = objects(record.uris).map(({ uri }) => text(uri)).filter(Boolean);
  return [...blocks, ...[url, ...links].map(linkBlock)].join("");
}

/**
 * Mobilizon turns an address inside a text into a link too, but with attributes of its own, so a
 * stranger's text cannot pass for the block `description` writes first.
 * @param {string|null} html description of an event in Mobilizon
 * @returns {string|null} the address of its record on atmo, escaped as in the link
 */
const linkedRecord = (html) => /<p><a href="([^"]*)">/.exec(html ?? "")?.[1] ?? null;

/**
 * @param {object} record value of a `community.lexicon.calendar.event`
 * @param {string} uri its `at://` address
 * @param {string} appview address of atmo
 * @returns {{event: object, unmapped: string[]}} what Mobilizon gets, and the fields nothing there can hold
 * @throws {UnmappableError}
 */
function translate(record, uri, appview) {
  if (!record || typeof record !== "object" || Array.isArray(record)) {
    throw new UnmappableError("record is not an object");
  }
  const title = text(record.name);
  if (!title) {
    throw new UnmappableError("name is missing");
  }
  const beginsOn = time(record.startsAt, "startsAt");
  const endsOn = record.endsAt ? time(record.endsAt, "endsAt") : null;
  if (endsOn && endsOn < beginsOn) {
    throw new UnmappableError("endsAt lies before startsAt");
  }
  const status = STATUSES[token(record, "status", Object.keys(STATUSES))];
  const mode = token(record, "mode", MODES);
  const locations = objects(record.locations);
  const used = new Set();
  const place = mode === "virtual" ? null : physicalAddress(locations, used);
  const online = mode === "inperson" ? "" : text(first(locations, [ONLINE], used)?.uri);
  return {
    event: {
      title,
      description: description(record, eventUrl(appview, uri)),
      beginsOn,
      endsOn,
      status,
      visibility: "PUBLIC",
      draft: false,
      onlineAddress: online || null,
      physicalAddress: place,
    },
    unmapped: [
      ...Object.keys(record).filter((field) => !MAPPED_FIELDS.includes(field)).sort(),
      ...locations.flatMap((location, index) => (used.has(location) ? [] : [`locations[${index}]:${location.$type ?? "untyped"}`])),
    ],
  };
}

module.exports = { COLLECTION, UnmappableError, escaped, eventUrl, linkedRecord, split, translate };
