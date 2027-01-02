"use strict";

const assert = require("node:assert/strict");
const { once } = require("node:events");
const { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const net = require("node:net");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const test = require("node:test");

const { download, notPublic, ofThisMachine, upload } = require("../../../../../files/javascript/engine/transfer");

const ADDRESSES = {
  "public.example": ["203.0.112.7"],
  "inside.example": ["10.1.2.3"],
  "self.example": ["127.0.0.1"],
  "both.example": ["203.0.112.7", "10.1.2.3"],
  "store.example": ["203.0.112.8"],
};
const REFUSED = { name: "RefusedError", transient: false };

const resolve = (hostname, options, done) =>
  done(null, ADDRESSES[hostname].map((address) => ({ address, family: 4 })));

function place(context) {
  const directory = mkdtempSync(join(tmpdir(), "nodered-"));
  context.after(() => rmSync(directory, { recursive: true, force: true }));
  return join(directory, "file");
}

async function web(context, answers) {
  const calls = [];
  const server = http.createServer(async (request, response) => {
    const chunks = [];
    for await (const chunk of request) {
      chunks.push(chunk);
    }
    calls.push({ host: request.headers["x-host"], authorization: request.headers.authorization, length: request.headers["content-length"], body: Buffer.concat(chunks).toString() });
    answers[request.url](response, request);
  });
  server.listen(0, "127.0.0.1");
  context.after(() => {
    server.closeAllConnections();
    server.close();
  });
  await once(server, "listening");
  const here = [{ address: "127.0.0.1", family: 4 }];
  const open = (url, options, answered) => {
    const lookup = (name, wishes, done) => options.lookup(url.hostname, { all: true }, (error) => (error ? done(error) : wishes.all ? done(null, here) : done(null, "127.0.0.1", 4)));
    const headers = { ...options.headers, "x-host": url.host };
    return http.request(new URL(url.pathname + url.search, `http://home.test:${server.address().port}`), { ...options, headers, lookup }, answered);
  };
  return { calls, network: { resolve, open } };
}

const leadingTo = (location) => (response) => response.writeHead(302, { location }).end();

test("addresses of the inside are known in every spelling", () => {
  const inside = ["10.0.0.1", "172.16.9.9", "192.168.1.1", "100.64.0.1", "127.0.0.1", "169.254.169.254", "0.0.0.0", "224.0.0.1", "::1", "fe80::1%eth0", "fd00::1", "::ffff:10.0.0.1"];
  assert.deepEqual(inside.filter((address) => !notPublic(address)), []);
  assert.deepEqual(["203.0.112.7", "2a00:1450::1", "192.88.99.10"].filter(notPublic), []);
  assert.deepEqual(["127.0.0.1", "::ffff:127.0.0.1", "169.254.169.254", "0.1.2.3", "ff02::1"].filter((address) => !ofThisMachine(address)), []);
  assert.deepEqual(["10.0.0.1", "::ffff:192.168.1.1", "fd00::1"].filter(ofThisMachine), []);
});

test("nothing is loaded from an address of the inside, whatever name leads there", async (context) => {
  const target = place(context);
  for (const address of ["http://inside.example/a", "http://self.example/a", "http://both.example/a", "http://10.1.2.3/a", "http://[::1]/a", "http://2130706433/a"]) {
    await assert.rejects(download(address, { target }, { resolve }), REFUSED, address);
  }
  assert.equal(existsSync(target), false);
});

test("only a web address with a host and a valid port is loaded", async (context) => {
  const target = place(context);
  for (const address of ["file:///etc/passwd", "ftp://public.example/a", "http://", "http://public.example:0/a", "http://public.example:99999/a", ""]) {
    await assert.rejects(download(address, { target }, { resolve }), REFUSED, address);
  }
});

test("a server of the platform may lie inside the network, but not on this machine and at no other port", async (context) => {
  const target = place(context);
  const { calls, network } = await web(context, { "/a": (response) => response.end("picture") });
  const trusted = ["http://self.example", "http://inside.example"];
  await assert.rejects(download("http://self.example/a", { target, trusted }, network), REFUSED);
  await assert.rejects(download("http://inside.example:5432/a", { target, trusted }, network), REFUSED);
  await download("http://inside.example/a", { target, trusted }, network);
  assert.deepEqual(calls.map(({ host }) => host), ["inside.example"]);
});

test("a file is written to disk as it comes", async (context) => {
  const target = place(context);
  const { calls, network } = await web(context, { "/a?b=c": (response) => response.end("picture") });
  await download("https://public.example/a?b=c", { target, headers: { authorization: "Bearer t" } }, network);
  assert.equal(readFileSync(target, "utf8"), "picture");
  assert.deepEqual(calls.map(({ host, authorization }) => [host, authorization]), [["public.example", "Bearer t"]]);
});

test("an encrypted call goes to the checked address and asks there for the host by its name", async (context) => {
  const greeting = Promise.withResolvers();
  const server = net.createServer((socket) => socket.once("data", (data) => (greeting.resolve(data.toString("latin1")), socket.destroy())));
  server.listen(0, "127.0.0.1");
  context.after(() => server.close());
  await once(server, "listening");
  const dialled = [];
  const open = (url, options, answered) => {
    const lookup = (name, wishes, done) =>
      options.lookup(name, { all: true }, (error, found) => {
        dialled.push(...found.map(({ address }) => address));
        done(error, wishes.all ? [{ address: "127.0.0.1", family: 4 }] : "127.0.0.1", 4);
      });
    return https.request(url, { ...options, lookup, port: server.address().port }, answered);
  };
  await assert.rejects(download("https://public.example/a", { target: place(context) }, { resolve, open }), { transient: true });
  assert.deepEqual(dialled, ADDRESSES["public.example"]);
  assert.ok((await greeting.promise).includes("public.example"));
});

test("a redirect to another server gets no credentials, not even on the way back", async (context) => {
  const target = place(context);
  const { calls, network } = await web(context, {
    "/a": leadingTo("/b"),
    "/b": leadingTo("https://store.example/c"),
    "/c": leadingTo("https://public.example/d"),
    "/d": (response) => response.end("picture"),
  });
  await download("https://public.example/a", { target, headers: { authorization: "Bearer t" } }, network);
  assert.equal(readFileSync(target, "utf8"), "picture");
  assert.deepEqual(calls.map(({ host, authorization }) => [host, authorization]), [
    ["public.example", "Bearer t"],
    ["public.example", "Bearer t"],
    ["store.example", undefined],
    ["public.example", undefined],
  ]);
});

test("a redirect to the inside or in circles is refused", async (context) => {
  const target = place(context);
  const { network } = await web(context, { "/in": leadingTo("http://10.1.2.3/a"), "/file": leadingTo("file:///etc/passwd"), "/loop": leadingTo("/loop") });
  for (const path of ["in", "file", "loop"]) {
    await assert.rejects(download(`https://public.example/${path}`, { target }, network), REFUSED, path);
  }
});

test("a refused download names the place, the status and what the server asks for", async (context) => {
  const target = place(context);
  const { network } = await web(context, { "/a?token=hidden": (response) => response.writeHead(429, { "retry-after": "7" }).end("Dear diary") });
  await assert.rejects(download("https://public.example/a?token=hidden", { target }, network), (error) => {
    assert.equal(error.message, "GET https://public.example/a answered 429");
    assert.deepEqual([error.status, error.transient, error.headers["retry-after"]], [429, true, "7"]);
    return true;
  });
});

test("a download that breaks off or falls silent can be tried again", async (context) => {
  const target = place(context);
  const { network } = await web(context, {
    "/cut": (response, request) => {
      response.writeHead(200, { "content-length": "100" });
      response.write("half", () => request.socket.destroy());
    },
    "/silent": (response) => response.writeHead(200).write("half"),
  });
  for (const path of ["cut", "silent"]) {
    await assert.rejects(download(`https://public.example/${path}`, { target, timeoutSeconds: 0.2 }, network), { name: "RequestError", status: null, transient: true }, path);
  }
});

test("a file goes out from disk with its size", async (context) => {
  const source = place(context);
  writeFileSync(source, "picture");
  const { calls, network } = await web(context, { "/store?signature=x": (response) => response.writeHead(201).end() });
  await upload("https://public.example/store?signature=x", { source, headers: { authorization: "Bearer t" } }, network);
  assert.deepEqual(calls, [{ host: "public.example", authorization: "Bearer t", length: "7", body: "picture" }]);
});

test("a file follows no redirect and reaches nothing on this machine", async (context) => {
  const source = place(context);
  writeFileSync(source, "picture");
  const { calls, network } = await web(context, { "/moved": leadingTo("https://store.example/other"), "/full": (response) => response.writeHead(507).end() });
  await assert.rejects(upload("https://public.example/moved", { source }, network), { status: 302, transient: false });
  await assert.rejects(upload("https://public.example/full", { source }, network), { status: 507, transient: true });
  await assert.rejects(upload("http://self.example/store", { source }, network), REFUSED);
  assert.equal(calls.length, 2);
});
