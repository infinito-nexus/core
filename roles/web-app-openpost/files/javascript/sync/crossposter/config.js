"use strict";

const { hashtags } = require("./adapt");

const TOKENLESS = new Set(["peertube"]);
const MODES = ["review", "auto"];
const VISIBILITIES = ["public", "unlisted", "private", "direct"];
const MEDIA = ["any", "required", "none"];
const OWN_APPLICATION = "OpenPost";

const bare = (tag) => String(tag).toLowerCase().replace(/^#+/, "");

/** @returns {object[]} the routes with what they may leave out */
const routesOf = ({ routes }) =>
  routes.map((route) => ({ ...route, name: String(route.name ?? ""), mode: route.mode || MODES[0], source: { ...route.source, base_url: route.source.base_url.replace(/\/+$/, "") } }));

/** @returns {string} what the source of a route is; another one starts the route afresh */
const identity = ({ source }) => `${source.platform} ${source.base_url} ${source.account}`;

const template = ({ attribution }, network) => attribution[network] ?? attribution.default;

/**
 * @param {object} route
 * @param {object} item a post of its source
 * @param {string} optOutTag
 * @returns {string} why the route leaves the post out, empty when it takes it
 */
function refusal({ filters }, item, optOutTag) {
  const tags = new Set([...item.tags, ...hashtags(item.text)].map(bare));
  const wanted = (filters.tags ?? []).map(bare);
  const reasons = {
    "opt-out": tags.has(bare(optOutTag)),
    loop: item.application === OWN_APPLICATION,
    visibility: !filters.visibility.includes(item.visibility),
    reply: filters.exclude_replies && item.in_reply_to !== "",
    reblog: filters.exclude_reblogs && item.reblog,
    tags: wanted.length > 0 && !wanted.some((tag) => tags.has(tag)),
    media: (filters.media === "required" && !item.media.length) || (filters.media === "none" && item.media.length > 0),
  };
  return Object.keys(reasons).find((reason) => reasons[reason]) ?? "";
}

/** @returns {boolean} an onion address has no certificate, its name is the key already */
function reachable(address, torSuffix) {
  const { protocol, hostname } = URL.canParse(address) ? new URL(address) : {};
  return protocol === "https:" || (protocol === "http:" && torSuffix !== "" && hostname.endsWith(torSuffix));
}

function* faults(route, { platform, tor_suffix }) {
  const { source = {}, filters = {}, targets = {}, mode, attribution = {} } = route;
  const unknown = (filters.visibility ?? []).filter((visibility) => !VISIBILITIES.includes(visibility));
  yield [source.platform === platform, "source.platform", `${source.platform} is not ${platform}`];
  yield [reachable(source.base_url, tor_suffix), "source.base_url", "must be an https:// URL, or http:// for an onion service"];
  yield [Boolean(source.account), "source.account", "names no account"];
  yield [filters.visibility?.length > 0, "filters.visibility", "lists no visibility"];
  yield [!unknown.length, "filters.visibility", `${unknown.join(", ")} are unknown`];
  yield [MEDIA.includes(filters.media), "filters.media", `${filters.media} is not one of ${MEDIA.join(", ")}`];
  yield [Boolean(targets.accounts?.length) !== Boolean(targets.social_set), "targets", "name either accounts or one social_set"];
  yield [!mode || MODES.includes(mode), "mode", `${mode} is not one of ${MODES.join(", ")}`];
  yield ["default" in attribution, "attribution.default", "the default template is missing"];
  for (const [network, text] of Object.entries(attribution)) {
    yield [text.includes("{text}"), `attribution.${network}`, "the template must contain {text}"];
  }
  yield [TOKENLESS.has(source.platform) || Boolean(source.token), "source.token", "is missing"];
}

/**
 * @param {object} settings
 * @returns {string} the first thing that is wrong, with the route and the field it stands in, empty when all is right
 */
function fault({ routes, route_names, ...settings }) {
  const twice = route_names.find((name, index) => route_names.indexOf(name) !== index);
  if (twice !== undefined) {
    return `route '${twice}': name: is used more than once`;
  }
  for (const route of routes) {
    if (!route.name) {
      return "route '<unnamed>': name: every route needs a name";
    }
    for (const [right, field, message] of faults(route, settings)) {
      if (!right) {
        return `route '${route.name}': ${field}: ${message}`;
      }
    }
  }
  return "";
}

module.exports = { fault, identity, refusal, routesOf, template };
