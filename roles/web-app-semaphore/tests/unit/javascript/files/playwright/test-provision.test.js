const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { plantedCopy } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/plant.js"));
const { askedSuites, suiteGaps } = require("./suite-gates");

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/test-provision.js");
const SUITE = "provision";
const URL_UNDER_TEST = new URL("https://pve.example.org:8606/api2/json/version");

/**
 * Args:
 *   calls: collects `{url, options}` of every request.
 *
 * Returns:
 *   A `node:https` whose request answers 200 with an empty JSON body without a socket.
 */
function fakeHttps(calls) {
  return {
    request(url, options, callback) {
      calls.push({ url, options });
      const request = new EventEmitter();
      request.destroy = (error) => request.emit("error", error);
      request.end = () => {
        const response = new EventEmitter();
        response.statusCode = 200;
        response.setEncoding = () => {};
        callback(response);
        process.nextTick(() => {
          response.emit("data", "{}");
          response.emit("end");
        });
      };
      return request;
    },
  };
}

/**
 * Args:
 *   file: the spec file to load.
 *   calls: collects the requests of its `node:https`.
 *
 * Returns:
 *   `pinnedGet` of the spec.
 */
function load(file, calls) {
  return loadInternals(
    file,
    ["pinnedGet"],
    {
      "node:crypto": require("node:crypto"),
      "node:dgram": require("node:dgram"),
      "node:dns": require("node:dns"),
      "node:https": fakeHttps(calls),
      "node:net": require("node:net"),
      "node:tls": require("node:tls"),
      "@playwright/test": { test: () => {}, expect: () => ({}) },
      "./timeouts": { resolveTimeout: (ms) => ms },
    },
    { URL, Buffer },
  ).pinnedGet;
}

function planted(old, replacement) {
  return plantedCopy(SPEC, old, replacement);
}

test("pinnedGet opens a fresh TLS session that no caller option can pool", async () => {
  const calls = [];
  const answer = await load(SPEC, calls)(URL_UNDER_TEST, { ca: "PINNED", agent: "pooled" }, "Proxmox VE API");
  assert.equal(answer.status, 200);
  assert.equal(JSON.stringify(answer.json), "{}");
  const { options } = calls[0];
  assert.equal(options.agent, false, "a pooled keep-alive socket would skip the handshake that checks the pin");
  assert.equal(options.rejectUnauthorized, true);
  assert.equal(options.ca, "PINNED");
});

test("negative control: a request on the shared agent is caught", async () => {
  const calls = [];
  await load(planted("agent: false, ", ""), calls)(URL_UNDER_TEST, { ca: "PINNED" }, "Proxmox VE API");
  assert.notEqual(calls[0].options.agent, false);
});

/**
 * Args:
 *   file: the spec file to load.
 *   program: the text `openbao_probe.py` holds.
 *
 * Returns:
 *   `openbaoProbe` of the spec, reading `program`.
 */
function loadProbe(file, program) {
  return loadInternals(
    file,
    ["openbaoProbe"],
    { "node:fs": { readFileSync: () => program }, "@playwright/test": { test: () => {}, expect: () => ({}) } },
    { URL, Buffer, __dirname: "/probe" },
  ).openbaoProbe;
}

const WITHOUT_NEWLINE_GUARD = 'program.endsWith("\\n") ? program : `${program}\\n`';

test("openbaoProbe ends the heredoc on its own line whether or not the program ends with a newline", () => {
  for (const program of ["print(1)", "print(1)\n"]) {
    assert.equal(loadProbe(SPEC, program)("logins"), `exec python3 -I - logins "$@" <<'PY'\nprint(1)\nPY\n`);
  }
});

test("negative control: a program without a trailing newline glues the terminator onto its last line", () => {
  assert.equal(loadProbe(planted(WITHOUT_NEWLINE_GUARD, "program"), "print(1)")("logins"), `exec python3 -I - logins "$@" <<'PY'\nprint(1)PY\n`);
});

const TXT = 16;
const RRSIG = 46;

/**
 * Args:
 *   rcode: the RCODE of the answer.
 *   records: `{ type, rdata }` per answer record.
 *
 * Returns:
 *   A DNS answer to `a.example.test` TXT whose records point at the question name.
 */
function answerBuffer(rcode, records) {
  const header = Buffer.alloc(12);
  header.writeUInt16BE(0x8180 | rcode, 2);
  header.writeUInt16BE(1, 4);
  header.writeUInt16BE(records.length, 6);
  const question = Buffer.concat([Buffer.from([1, 97, 0]), Buffer.from([0, TXT, 0, 1])]);
  const parts = records.map(({ type, rdata }) => {
    const fixed = Buffer.alloc(10);
    fixed.writeUInt16BE(type, 0);
    fixed.writeUInt16BE(1, 2);
    fixed.writeUInt16BE(rdata.length, 8);
    return Buffer.concat([Buffer.from([0xc0, 12]), fixed, rdata]);
  });
  return Buffer.concat([header, question, ...parts]);
}

function txtRdata(text) {
  return Buffer.concat([Buffer.from([text.length]), Buffer.from(text)]);
}

/**
 * Args:
 *   file: the spec file to load.
 *   env: the PROVISION_DNS_KNOT_SECONDARIES value.
 *   answers: the answer each secondary port sends, by port.
 *
 * Returns:
 *   The helpers of the spec with `dgram`, `dns` and `expect.poll` faked.
 */
function loadKnot(file, env, answers) {
  process.env.PROVISION_DNS_KNOT_SECONDARIES = env;
  const dgram = {
    createSocket: () => {
      const socket = new EventEmitter();
      socket.once = socket.once.bind(socket);
      socket.close = () => {};
      socket.send = (message, port) => process.nextTick(() => socket.emit("message", answers[port]));
      return socket;
    },
  };
  const poll = (fn) => ({
    toBe: async (wanted) => {
      const got = await fn();
      if (got !== wanted) {
        throw new Error(`expected ${wanted}, got ${got}`);
      }
    },
  });
  return loadInternals(
    file,
    ["knotSecondaries", "parseAnswer", "dnssecQuestion", "txtState", "expectTxtOnSecondaries", "rcodeName"],
    {
      "node:crypto": require("node:crypto"),
      "node:dgram": dgram,
      "node:dns": { promises: { lookup: async (host) => ({ address: host, family: 4 }) } },
      "@playwright/test": { test: () => {}, expect: { poll } },
      "../timeouts": { resolveTimeout: (ms) => ms },
      "../personas": { decodeDotenvQuotedValue: (value) => value.replace(/^"|"$/g, "") },
    },
    { URL, Buffer, setTimeout, clearTimeout },
  );
}

const KNOT = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/lib/knot.js");
const SIGNED = answerBuffer(0, [
  { type: TXT, rdata: txtRdata("seen") },
  { type: RRSIG, rdata: Buffer.alloc(4) },
]);
const UNSIGNED = answerBuffer(0, [{ type: TXT, rdata: txtRdata("seen") }]);
const EMPTY = answerBuffer(3, []);

test("knotSecondaries reads one server per entry and none for an empty value", () => {
  assert.deepEqual(structuredClone(loadKnot(KNOT, '"10.0.0.2:53,fd00::3:5353"', {}).knotSecondaries()), [
    { host: "10.0.0.2", port: 53 },
    { host: "fd00::3", port: 5353 },
  ]);
  assert.deepEqual(structuredClone(loadKnot(KNOT, '""', {}).knotSecondaries()), []);
});

test("rcodeName names a known RCODE and spells out an unknown one", () => {
  const { rcodeName } = loadKnot(KNOT, '""', {});
  assert.equal(rcodeName(5), "REFUSED");
  assert.equal(rcodeName(3), "RCODE 3");
});

test("dnssecQuestion sets the DNSSEC OK bit", () => {
  const question = loadKnot(KNOT, '""', {}).dnssecQuestion("a.example.test", TXT);
  assert.equal(question.readUInt16BE(10), 1, "one additional record");
  assert.equal(question.readUInt16BE(question.length - 4), 0x8000);
});

test("a signed answer with the written text is signed, an unsigned or foreign one is not, an empty one is none", () => {
  const { parseAnswer, txtState } = loadKnot(KNOT, '""', {});
  assert.equal(txtState(parseAnswer(SIGNED), "seen"), "signed seen");
  assert.equal(txtState(parseAnswer(SIGNED), "other"), "signed seen");
  assert.equal(txtState(parseAnswer(UNSIGNED), "seen"), "unsigned seen");
  assert.equal(txtState(parseAnswer(EMPTY), "seen"), "none");
});

test("every secondary has to answer the record signed", async () => {
  const { expectTxtOnSecondaries } = loadKnot(KNOT, '"10.0.0.2:5301,10.0.0.3:5302"', { 5301: SIGNED, 5302: SIGNED });
  await expectTxtOnSecondaries([{ host: "10.0.0.2", port: 5301 }, { host: "10.0.0.3", port: 5302 }], "a.example.test", "seen", "write");
});

test("negative control: a secondary that never gets the record fails the check", async () => {
  const { expectTxtOnSecondaries } = loadKnot(KNOT, '""', { 5301: SIGNED, 5302: EMPTY });
  await assert.rejects(
    expectTxtOnSecondaries([{ host: "10.0.0.2", port: 5301 }, { host: "10.0.0.3", port: 5302 }], "a.example.test", "seen", "write"),
    /expected signed seen, got none/,
  );
});

test("negative control: a secondary that answers the record unsigned fails the check", async () => {
  const { expectTxtOnSecondaries } = loadKnot(KNOT, '""', { 5301: UNSIGNED });
  await assert.rejects(expectTxtOnSecondaries([{ host: "10.0.0.2", port: 5301 }], "a.example.test", "seen", "write"), /unsigned seen/);
});

test("after the delete every secondary has to answer no record, a lingering one fails", async () => {
  const gone = loadKnot(KNOT, '""', { 5301: EMPTY });
  await gone.expectTxtOnSecondaries([{ host: "10.0.0.2", port: 5301 }], "a.example.test", null, "delete");
  const lingering = loadKnot(KNOT, '""', { 5301: SIGNED });
  await assert.rejects(lingering.expectTxtOnSecondaries([{ host: "10.0.0.2", port: 5301 }], "a.example.test", null, "delete"), /expected none, got signed seen/);
});

test("negative control: a check that drops the RRSIG requirement takes the unsigned answer", async () => {
  const dropped = plantedCopy(KNOT, "answer.texts.includes(text) && signed", "answer.texts.includes(text)");
  const { expectTxtOnSecondaries } = loadKnot(dropped, '""', { 5301: UNSIGNED });
  await expectTxtOnSecondaries([{ host: "10.0.0.2", port: 5301 }], "a.example.test", "seen", "write");
});

test("every suite a provision test asks for is declared and the reverse", async () => {
  const asked = await askedSuites(path.basename(SPEC), (part) => part);
  assert.deepEqual(suiteGaps(SUITE, asked), { undeclared: [], unasked: [] });
});

test("negative control: provision tests that ask for an undeclared part are reported", async () => {
  const asked = await askedSuites(path.basename(SPEC), (part) => (part === "5" ? "99" : part));
  assert.deepEqual(suiteGaps(SUITE, asked), { undeclared: [`${SUITE}-99`], unasked: [`${SUITE}-5`] });
});
