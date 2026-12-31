const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { once } = require("node:events");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const { digestOf, renew, serverOf } = require(
  path.join(PROJECT_ROOT, "roles/web-svc-cdn/files/javascript/serve_mirror.js"),
);
const style = (name, version) => `/npm/${name}@${version}/app.css`;

/**
 * @param {object} t the running test
 * @returns {string} an empty folder, gone after the test
 */
function folderFor(t) {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "cdn-mirror-"));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  return folder;
}

/**
 * @param {string} version the version of both packages
 * @param {string} text what their style sheet holds
 * @returns {function(string): void} a build of the mirror
 */
function packages(version, text) {
  return (fresh) => {
    for (const name of ["demo", "@demo/part"]) {
      const file = path.join(fresh, style(name, version));
      fs.mkdirSync(path.dirname(file), { recursive: true });
      fs.writeFileSync(file, text);
    }
  };
}

/**
 * @param {object} t the running test
 * @param {string} root the folder of the mirror
 * @returns {Promise<function(string, string): Promise<Array>>} asks the server with a method and a path
 */
async function served(t, root) {
  const server = serverOf(root).listen(0, "127.0.0.1");
  t.after(() => server.close());
  await once(server, "listening");
  return async (method, target) => {
    const { port } = server.address();
    const request = http.request({ host: "127.0.0.1", port, method, path: target, agent: false });
    const [answer] = await once(request.end(), "response");
    const body = Buffer.concat(await answer.toArray()).toString();
    return [answer.statusCode, answer.headers["content-type"], body];
  };
}

test("a file of a package is served, and nothing beside the mirror", async (t) => {
  const folder = folderFor(t);
  const root = path.join(folder, "mirror");
  renew(root, "one", packages("1.0.0", "a {}"));
  fs.writeFileSync(path.join(folder, "mirror-secret"), "secret");
  fs.symlinkSync(path.join(folder, "mirror-secret"), path.join(root, "npm", "way-out"));
  const ask = await served(t, root);
  assert.deepEqual(await ask("GET", style("demo", "1.0.0")), [200, "text/css", "a {}"]);
  assert.deepEqual(await ask("HEAD", style("demo", "1.0.0")), [200, "text/css", ""]);
  assert.equal((await ask("POST", style("demo", "1.0.0")))[0], 405);
  for (const target of [
    "/npm/",
    "/.built-from",
    "/npm/way-out",
    "/../mirror-secret",
    "/..%2fmirror-secret",
    "/%zz",
    "/%00",
    style("demo", "2.0.0"),
  ]) {
    assert.deepEqual(await ask("GET", target), [404, undefined, ""], target);
  }
});

test("only another digest builds, and versions of earlier builds stay", async (t) => {
  const root = path.join(folderFor(t), "mirror");
  renew(root, "one", packages("1.0.0", "old"));
  renew(root, "one", () => assert.fail("built again from the same input"));
  renew(root, "two", packages("2.0.0", "new"));
  const ask = await served(t, root);
  for (const [version, text] of [["1.0.0", "old"], ["2.0.0", "new"]]) {
    for (const name of ["demo", "@demo/part"]) {
      assert.deepEqual(await ask("GET", style(name, version)), [200, "text/css", text]);
    }
  }
});

test("a version that is built again takes the new files", async (t) => {
  const root = path.join(folderFor(t), "mirror");
  renew(root, "one", packages("1.0.0", "old"));
  renew(root, "two", packages("1.0.0", "new"));
  const ask = await served(t, root);
  assert.deepEqual(await ask("GET", style("demo", "1.0.0")), [200, "text/css", "new"]);
});

test("a build that breaks off leaves the mirror as it was", async (t) => {
  const root = path.join(folderFor(t), "mirror");
  renew(root, "one", packages("1.0.0", "old"));
  assert.throws(
    () =>
      renew(root, "two", (fresh) => {
        packages("1.0.0", "half")(fresh);
        throw new Error("npm is out of reach");
      }),
    /npm is out of reach/,
  );
  const ask = await served(t, root);
  assert.deepEqual(await ask("GET", style("demo", "1.0.0")), [200, "text/css", "old"]);
  renew(root, "one", () => assert.fail("the mirror lost its mark"));
});

test("the digest knows the build script and the packages of every role", (t) => {
  const folder = folderFor(t);
  const script = path.join(folder, "build_assets.sh");
  const roles = path.join(folder, "pkgsrc");
  fs.mkdirSync(path.join(roles, "app"), { recursive: true });
  const files = [script, path.join(roles, "app/package.json"), path.join(roles, "app/package-lock.json")];
  for (const file of files) {
    fs.writeFileSync(file, "first");
  }
  const digests = [digestOf(script, roles)];
  assert.equal(digestOf(script, roles), digests[0]);
  for (const file of files) {
    fs.writeFileSync(file, "second");
    digests.push(digestOf(script, roles));
  }
  assert.equal(new Set(digests).size, 4);
});
