const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const SOURCE = fs.readFileSync(
  path.join(PROJECT_ROOT, "roles/web-app-cryptpad/files/javascript/first_start.js"),
  "utf8"
);

/**
 * Args:
 *   context: test context, which removes the folder of the server's decrees afterwards.
 *
 * Returns:
 *   run, which starts the script for that folder on the given file system, and read, which gives the decrees in it.
 */
function server(context) {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "cryptpad-first-start-"));
  context.after(() => fs.rmSync(data, { recursive: true }));
  const decreePath = path.join(data, "decrees");
  return {
    run: (disk) => {
      const modules = { "./config.js": { decreePath }, "node:crypto": require("node:crypto"), "node:fs": disk };
      vm.runInNewContext(SOURCE, { require: (name) => modules[name] });
    },
    read: () =>
      fs
        .readFileSync(path.join(decreePath, "decree.ndjson"), "utf8")
        .trim()
        .split("\n")
        .map((line) => JSON.parse(line)),
  };
}

test("empty data gets a random secret of 32 bytes and a closed registration before CryptPad starts", (context) => {
  const [first, second] = [server(context), server(context)];
  first.run(fs);
  second.run(fs);
  const [[secretDecree, registrationDecree], [otherSecretDecree]] = [first.read(), second.read()];
  assert.equal(secretDecree[0], "SET_BEARER_SECRET");
  assert.equal(Buffer.from(secretDecree[1][0], "base64").length, 32);
  assert.notEqual(secretDecree[1][0], otherSecretDecree[1][0]);
  assert.deepEqual(registrationDecree.slice(0, 2), ["RESTRICT_REGISTRATION", [true]]);
});

test("a server that has decrees keeps them", (context) => {
  const { run, read } = server(context);
  run(fs);
  const decrees = read();
  run(fs);
  assert.deepEqual(read(), decrees);
});

test("a start that ended in the middle of the writing is repaired by the next one", (context) => {
  const { run, read } = server(context);
  const fullDisk = {
    ...fs,
    writeFileSync: (file, text, options) => {
      fs.writeFileSync(file, text.slice(0, 10), options);
      throw new Error("no space left");
    },
  };
  assert.throws(() => run(fullDisk), /no space left/);
  run(fs);
  assert.equal(read().length, 2);
});
