"use strict";

const { lookup } = require("node:dns");
const { createReadStream, createWriteStream, statSync } = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const { BlockList, isIP } = require("node:net");
const { pipeline } = require("node:stream/promises");

const { PublicError, RequestError } = require("./http");

const REDIRECTS = [301, 302, 303, 307, 308];
const MAX_REDIRECTS = 10;
const OF_THIS_MACHINE = ["0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "224.0.0.0/4", "::/128", "::1/128", "fe80::/10", "ff00::/8"];
const NOT_PUBLIC = [
  ...OF_THIS_MACHINE,
  ...["10.0.0.0/8", "100.64.0.0/10", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16"],
  ...["198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "240.0.0.0/4"],
  ...["64:ff9b:1::/48", "100::/64", "2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20", "fc00::/7"],
];

class RefusedError extends PublicError {
  constructor(method, address, reason) {
    super(`${method} ${address} is refused: ${reason}`);
    this.name = "RefusedError";
    this.transient = false;
  }
}

const family = (address) => (isIP(address) === 6 ? "ipv6" : "ipv4");

/**
 * @param {string[]} networks in CIDR notation
 * @returns {(address: string) => boolean} whether the address lies in one of them, also when it is an IPv4 address written as IPv6
 */
function within(networks) {
  const list = new BlockList();
  for (const network of networks) {
    const [address, prefix] = network.split("/");
    list.addSubnet(address, Number(prefix), family(address));
  }
  return (address) => {
    const bare = address.split("%")[0];
    return list.check(bare, family(bare));
  };
}

const ofThisMachine = within(OF_THIS_MACHINE);
const notPublic = within(NOT_PUBLIC);

/** @returns {URL} the address when it can be loaded over the web */
function reachable(method, address) {
  const url = URL.canParse(address) ? new URL(address) : null;
  if (!url || !["http:", "https:"].includes(url.protocol) || !url.hostname || url.port === "0") {
    throw new RefusedError(method, "an address", "only http and https addresses with a host and a valid port can be loaded");
  }
  return url;
}

function guarded(method, url, refuses, resolve) {
  return (hostname, options, done) =>
    resolve(hostname, { ...options, all: true }, (error, found) => {
      const wrong = error ? undefined : found.find(({ address }) => refuses(address));
      if (error || wrong) {
        done(error ?? new RefusedError(method, url.origin, `${hostname} resolves to ${wrong.address}`));
      } else if (options.all) {
        done(null, found);
      } else {
        done(null, found[0].address, found[0].family);
      }
    });
}

const dial = (url, options, answered) => (url.protocol === "https:" ? https : http).request(url, options, answered);

function send(method, url, { headers, source, refuses, timeoutSeconds, resolve = lookup, open = dial }) {
  const literal = url.hostname.replace(/^\[|\]$/g, "");
  if (isIP(literal) && refuses(literal)) {
    throw new RefusedError(method, url.origin, "its host is an address of the inside");
  }
  return new Promise((answered, failed) => {
    const options = { method, headers, agent: false, timeout: timeoutSeconds * 1000, lookup: guarded(method, url, refuses, resolve) };
    const call = open(url, options, answered);
    call.on("timeout", () => call.destroy(Object.assign(new Error("no answer in time"), { code: "ETIMEDOUT" })));
    call.on("error", failed);
    if (source) {
      pipeline(createReadStream(source), call).catch(failed);
    } else {
      call.end();
    }
  });
}

async function transfer(method, url, options, receive) {
  const address = `${url.origin}${url.pathname}`;
  try {
    const answer = await send(method, url, options);
    if (REDIRECTS.includes(answer.statusCode) && answer.headers.location && options.forward) {
      answer.destroy();
      return new URL(answer.headers.location, url).href;
    }
    if (answer.statusCode < 200 || answer.statusCode > 299) {
      answer.destroy();
      throw new RequestError(method, address, answer.statusCode, answer.headers, "");
    }
    await receive(answer);
    return null;
  } catch (error) {
    throw error instanceof PublicError ? error : new RequestError(method, address, null, {}, error.code || error.name);
  }
}

/**
 * Loads a file to disk without keeping it in memory. The address may come from a stranger, so a host
 * that resolves to an address inside the network is refused, also after a redirect.
 * @param {string} address
 * @param {object} options
 * @param {string} options.target path of the file
 * @param {Record<string, string>} [options.headers] left out as soon as a redirect leads to another origin
 * @param {string[]} [options.trusted] origins of the platform itself, which may lie inside the network
 * @param {number} [options.timeoutSeconds] how long the other side may stay silent
 * @param {{resolve?: typeof lookup, open?: typeof dial}} [network]
 */
async function download(address, { target, headers = {}, trusted = [], timeoutSeconds = 60 }, network = {}) {
  let url = reachable("GET", address);
  let sent = headers;
  for (let hops = 0; hops <= MAX_REDIRECTS; hops += 1) {
    const refuses = trusted.includes(url.origin) ? ofThisMachine : notPublic;
    const options = { headers: sent, refuses, timeoutSeconds, forward: true, ...network };
    const location = await transfer("GET", url, options, (answer) => pipeline(answer, createWriteStream(target)));
    if (location === null) {
      return;
    }
    const next = reachable("GET", location);
    sent = next.origin === url.origin ? sent : {};
    url = next;
  }
  throw new RefusedError("GET", url.origin, `it redirects more than ${MAX_REDIRECTS} times`);
}

/**
 * Sends a file from disk without keeping it in memory. A redirect fails.
 * @param {string} address
 * @param {object} options
 * @param {string} options.source path of the file
 * @param {string} [options.method]
 * @param {Record<string, string>} [options.headers]
 * @param {number} [options.timeoutSeconds] how long the other side may stay silent
 * @param {{resolve?: typeof lookup, open?: typeof dial}} [network]
 */
async function upload(address, { source, method = "PUT", headers = {}, timeoutSeconds = 1800 }, network = {}) {
  const sized = { ...headers, "Content-Length": String(statSync(source).size) };
  const options = { headers: sized, source, refuses: ofThisMachine, timeoutSeconds, forward: false, ...network };
  await transfer(method, reachable(method, address), options, async (answer) => {
    for await (const chunk of answer) {
      void chunk;
    }
  });
}

module.exports = { RefusedError, download, notPublic, ofThisMachine, upload };
