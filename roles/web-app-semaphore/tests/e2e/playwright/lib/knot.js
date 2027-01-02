const crypto = require("node:crypto");
const dgram = require("node:dgram");
const dns = require("node:dns");
const { expect } = require("@playwright/test");
const { resolveTimeout } = require("../timeouts");
const { decodeDotenvQuotedValue } = require("../personas");

const RECORD_MS = 2 * 60_000;
const DNS_QUERY_MS = 5_000;
const POLL_MS = 5_000;
const DNS_TYPES = { SOA: 6, A: 1, MX: 15, TXT: 16, RRSIG: 46, OPT: 41, TSIG: 250 };
const EDNS_PAYLOAD = 1232;
const EDNS_DNSSEC_OK = 0x8000;
const DNS_CLASS_IN = 1;
const DNS_RCODES = { 0: "NOERROR", 5: "REFUSED", 9: "NOTAUTH" };

function u16(value) {
  const buffer = Buffer.alloc(2);
  buffer.writeUInt16BE(value);
  return buffer;
}

function u32(value) {
  const buffer = Buffer.alloc(4);
  buffer.writeUInt32BE(value);
  return buffer;
}

/**
 * Args:
 *   name: a domain name, with or without its final dot.
 *
 * Returns:
 *   The name in DNS wire format, lowercased as TSIG hashes it.
 */
function wireName(name) {
  const labels = name.toLowerCase().replace(/\.$/, "").split(".").filter(Boolean);
  return Buffer.concat([...labels.map((label) => Buffer.concat([Buffer.from([label.length]), Buffer.from(label, "ascii")])), Buffer.from([0])]);
}

/**
 * Args:
 *   rcode: the numeric RCODE of an answer.
 *
 * Returns:
 *   Its name, `RCODE <n>` for one `DNS_RCODES` does not name.
 */
function rcodeName(rcode) {
  return rcode in DNS_RCODES ? DNS_RCODES[rcode] : `RCODE ${rcode}`;
}

/**
 * Returns:
 *   One `{ host, port }` per knot secondary the role's playwright env names, none for a single server.
 */
function knotSecondaries() {
  return decodeDotenvQuotedValue(process.env.PROVISION_DNS_KNOT_SECONDARIES || "")
    .split(",")
    .filter(Boolean)
    .map((entry) => {
      const colon = entry.lastIndexOf(":");
      return { host: entry.slice(0, colon), port: Number(entry.slice(colon + 1)) };
    });
}

/**
 * Args:
 *   name: the name to ask for.
 *   type: the numeric record type.
 *
 * Returns:
 *   A query that sets the DNSSEC OK bit, so a signed answer carries its RRSIG.
 */
function dnssecQuestion(name, type) {
  return Buffer.concat([
    u16(crypto.randomInt(0, 0x10000)),
    u16(0),
    u16(1),
    u16(0),
    u16(0),
    u16(1),
    wireName(name),
    u16(type),
    u16(DNS_CLASS_IN),
    Buffer.from([0]),
    u16(DNS_TYPES.OPT),
    u16(EDNS_PAYLOAD),
    u32(EDNS_DNSSEC_OK),
    u16(0),
  ]);
}

function skipWireName(buffer, start) {
  let offset = start;
  while (buffer[offset] !== 0) {
    if ((buffer[offset] & 0xc0) === 0xc0) {
      return offset + 2;
    }
    offset += buffer[offset] + 1;
  }
  return offset + 1;
}

/**
 * Args:
 *   buffer: a DNS answer.
 *
 * Returns:
 *   `{ rcode, types, texts }`: the RCODE name, the type of every record of the answer
 *   section and the joined strings of its TXT records.
 */
function parseAnswer(buffer) {
  const count = buffer.readUInt16BE(6);
  let offset = skipWireName(buffer, 12) + 4;
  const types = [];
  const texts = [];
  for (let index = 0; index < count; index += 1) {
    offset = skipWireName(buffer, offset);
    const type = buffer.readUInt16BE(offset);
    const length = buffer.readUInt16BE(offset + 8);
    const data = buffer.subarray(offset + 10, offset + 10 + length);
    types.push(type);
    if (type === DNS_TYPES.TXT) {
      const parts = [];
      for (let at = 0; at < data.length; at += data[at] + 1) {
        parts.push(data.subarray(at + 1, at + 1 + data[at]).toString("utf8"));
      }
      texts.push(parts.join(""));
    }
    offset += 10 + length;
  }
  return { rcode: rcodeName(buffer[3] & 0x0f), types, texts };
}

/**
 * Args:
 *   server: `{ host, port }` of a knot server.
 *   name: the name to ask for.
 *   type: the numeric record type.
 *
 * Returns:
 *   The parsed answer of `parseAnswer`.
 */
async function dnssecAnswer(server, name, type) {
  const message = dnssecQuestion(name, type);
  const { address, family } = await dns.promises.lookup(server.host);
  const reply = await new Promise((resolve, reject) => {
    const socket = dgram.createSocket(family === 6 ? "udp6" : "udp4");
    const timer = setTimeout(() => {
      socket.close();
      reject(new Error(`${server.host}:${server.port} did not answer ${name}`));
    }, resolveTimeout(DNS_QUERY_MS));
    socket.once("message", (answer) => {
      clearTimeout(timer);
      socket.close();
      resolve(answer);
    });
    socket.once("error", (error) => {
      clearTimeout(timer);
      socket.close();
      reject(error);
    });
    socket.send(message, server.port, address);
  });
  return parseAnswer(reply);
}

/**
 * Args:
 *   answer: the parsed answer of one TXT query.
 *   text: the text the answer has to hold, null for none.
 *
 * Returns:
 *   The state of the answer: `signed ${text}` for the text with an RRSIG, `none` without
 *   any text, and what the answer holds otherwise.
 */
function txtState(answer, text) {
  if (answer.texts.length === 0) {
    return "none";
  }
  const signed = answer.types.includes(DNS_TYPES.RRSIG);
  return answer.texts.includes(text) && signed ? `signed ${text}` : `${signed ? "signed" : "unsigned"} ${answer.texts.join(",")}`;
}

/**
 * Args:
 *   secondaries: `knotSecondaries()`.
 *   name: the TXT name.
 *   text: the text every secondary has to answer signed, null for none.
 *   what: the step the failure message names.
 */
async function expectTxtOnSecondaries(secondaries, name, text, what) {
  const wanted = text === null ? "none" : `signed ${text}`;
  for (const secondary of secondaries) {
    await expect
      .poll(async () => txtState(await dnssecAnswer(secondary, name, DNS_TYPES.TXT), text), {
        timeout: resolveTimeout(RECORD_MS),
        intervals: [POLL_MS],
        message: `${what}: the secondary ${secondary.host}:${secondary.port} must answer ${name} TXT as ${wanted}`,
      })
      .toBe(wanted);
  }
}

module.exports = {
  DNS_CLASS_IN,
  DNS_QUERY_MS,
  DNS_TYPES,
  POLL_MS,
  RECORD_MS,
  dnssecAnswer,
  dnssecQuestion,
  expectTxtOnSecondaries,
  knotSecondaries,
  parseAnswer,
  rcodeName,
  txtState,
  u16,
  u32,
  wireName,
};
