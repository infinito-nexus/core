const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const dotenv = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/dotenv.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/svc-dns-knot/tests/e2e/playwright/test-subzone.js");
const SIGNED = "dns: every server answers the subzone signed";
const SAME = "dns: every secondary holds the primary's subzone canary";
const TXT = 16;
const RRSIG = 46;

process.env.KNOT_ZONE = '"ws.example.test."';
process.env.KNOT_SERVERS = '"172.30.0.10:53"';

const internals = loadInternals(SPEC, ["knotServers", "servers", "zone"], { "./personas": dotenv }, {});

class Skipped extends Error {}

/**
 * Args:
 *   type: the record type.
 *   rdata: the record data.
 *
 * Returns:
 *   One answer record whose owner points back at the question name.
 */
function record(type, rdata) {
  const head = Buffer.alloc(12);
  head.writeUInt16BE(0xc00c, 0);
  head.writeUInt16BE(type, 2);
  head.writeUInt16BE(1, 4);
  head.writeUInt16BE(rdata.length, 10);
  return Buffer.concat([head, rdata]);
}

/**
 * Args:
 *   reply: { rcode, canary, signed } the fake server answers with.
 *   request: the question the spec sent.
 *
 * Returns:
 *   The DNS response to that question.
 */
function response(reply, request) {
  const answers = [];
  if (reply.canary !== undefined) {
    answers.push(record(TXT, Buffer.concat([Buffer.from([reply.canary.length]), Buffer.from(reply.canary)])));
  }
  if (reply.signed) {
    answers.push(record(RRSIG, Buffer.from([0, 1, 2, 3])));
  }
  const question = request.subarray(12, request.length - 11);
  const header = Buffer.alloc(12);
  header[3] = reply.rcode;
  header.writeUInt16BE(1, 4);
  header.writeUInt16BE(answers.length, 6);
  return Buffer.concat([header, question, ...answers]);
}

/**
 * Args:
 *   replies: per "host:port", the reply of that server.
 *   ipv6: the "host:port" of replies that KNOT_SERVER_IPV6 names.
 *
 * Returns:
 *   Per test name of the spec, "passed", "skipped" or the first line of the
 *   failure message, with KNOT_SERVERS naming every other replying server.
 */
async function runSpec(replies, ipv6 = "") {
  const saved = process.env.KNOT_SERVERS;
  const servers = Object.keys(replies).filter((server) => server !== ipv6);
  process.env.KNOT_SERVERS = `"${servers.join(",")}"`;
  process.env.KNOT_SERVER_IPV6 = `"${ipv6}"`;
  const registered = new Map();
  const test = (name, body) => registered.set(name, body);
  test.skip = (condition, reason) => {
    if (condition) {
      throw new Skipped(reason);
    }
  };
  const expect = (actual, message) => ({
    toBe: (expected) => assert.equal(actual, expected, message),
    toHaveLength: (expected) => assert.equal(actual.length, expected, message),
    toBeGreaterThan: (expected) => assert.ok(actual > expected, message),
  });
  const dgram = {
    createSocket: () => {
      let listener;
      return {
        once: (_event, callback) => {
          listener = callback;
        },
        send: (request, port, host) => listener(response(replies[`${host}:${port}`], request)),
        close: () => undefined,
      };
    },
  };
  try {
    loadInternals(
      SPEC,
      ["canary"],
      { "./personas": dotenv, "@playwright/test": { test, expect }, "node:dgram": dgram },
      { Buffer, setTimeout, clearTimeout },
    );
  } finally {
    process.env.KNOT_SERVERS = saved;
    delete process.env.KNOT_SERVER_IPV6;
  }
  const outcomes = {};
  for (const [name, body] of registered) {
    try {
      await body();
      outcomes[name] = "passed";
    } catch (error) {
      outcomes[name] = error instanceof Skipped ? "skipped" : error.message.split("\n")[0];
    }
  }
  return outcomes;
}

const PRIMARY = "172.30.0.10:53";
const PRIMARY_IPV6 = "fd53::10:53";
const SECONDARY = "172.30.0.11:53";
const GOOD = { rcode: 0, canary: "c1", signed: true };

test("a lone primary is still checked for a signed subzone canary", async () => {
  assert.deepEqual(await runSpec({ [PRIMARY]: GOOD }), { [SIGNED]: "passed", [SAME]: "skipped" });
});

test("a lone primary answering SERVFAIL for the subzone fails", async () => {
  const outcomes = await runSpec({ [PRIMARY]: { rcode: 2 } });
  assert.equal(outcomes[SIGNED], "172.30.0.10 must answer NOERROR");
});

test("a lone primary answering unsigned fails", async () => {
  const outcomes = await runSpec({ [PRIMARY]: { rcode: 0, canary: "c1", signed: false } });
  assert.equal(outcomes[SIGNED], "172.30.0.10 must answer with an RRSIG");
});

test("a lone primary is checked over IPv6 too and stays a lone primary", async () => {
  assert.deepEqual(await runSpec({ [PRIMARY]: GOOD, [PRIMARY_IPV6]: GOOD }, PRIMARY_IPV6), {
    [SIGNED]: "passed",
    [SAME]: "skipped",
  });
});

test("a primary answering SERVFAIL over IPv6 only fails", async () => {
  const outcomes = await runSpec({ [PRIMARY]: GOOD, [PRIMARY_IPV6]: { rcode: 2 } }, PRIMARY_IPV6);
  assert.equal(outcomes[SIGNED], "fd53::10 must answer NOERROR");
});

test("a secondary holding the primary's canary passes both checks", async () => {
  assert.deepEqual(await runSpec({ [PRIMARY]: GOOD, [SECONDARY]: GOOD }), { [SIGNED]: "passed", [SAME]: "passed" });
});

test("a secondary holding another canary fails the comparison only", async () => {
  const outcomes = await runSpec({ [PRIMARY]: GOOD, [SECONDARY]: { ...GOOD, canary: "c0" } });
  assert.equal(outcomes[SIGNED], "passed");
  assert.equal(outcomes[SAME], "every secondary must hold the primary's canary");
});

/**
 * Args:
 *   raw: the KNOT_SERVERS value to parse.
 *
 * Returns:
 *   The parsed servers rebuilt in this realm; strict deep equality compares
 *   prototypes, and the spec's arrays come from the vm context's own Array.
 */
function serversOf(raw) {
  return structuredClone(internals.knotServers(raw));
}

test("the dotenv-quoted server list the container receives yields a numeric port", () => {
  assert.deepEqual(structuredClone(internals.servers), [{ host: "172.30.0.10", port: 53 }]);
});

test("the dotenv-quoted zone loses its quotes and its trailing dot", () => {
  assert.equal(internals.zone, "ws.example.test");
});

test("every comma-separated entry becomes one server", () => {
  assert.deepEqual(serversOf('"10.0.0.1:53,10.0.0.2:5353"'), [
    { host: "10.0.0.1", port: 53 },
    { host: "10.0.0.2", port: 5353 },
  ]);
});

test("an IPv6 address keeps its colons in the host", () => {
  assert.deepEqual(serversOf('"fd00::10:53"'), [{ host: "fd00::10", port: 53 }]);
});

test("an unquoted value is read as it is", () => {
  assert.deepEqual(serversOf("172.30.0.10:53"), [{ host: "172.30.0.10", port: 53 }]);
});

test("an empty value yields no server", () => {
  assert.deepEqual(serversOf(undefined), []);
});
