/*
 * Builds the npm mirror in CDN_WEB_ROOT, the volume of its pod, and serves it.
 * ROLES_DIR holds <app>/package.json and <app>/package-lock.json.
 * Usage: serve_mirror.js BUILD_SCRIPT PORT
 */
"use strict";

const { execFileSync } = require("node:child_process");
const { createHash } = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { pipeline } = require("node:stream");

const MARK = ".built-from";
const TYPES = {
  ".css": "text/css",
  ".js": "text/javascript",
  ".json": "application/json",
  ".map": "application/json",
  ".mjs": "text/javascript",
  ".svg": "image/svg+xml",
  ".ttf": "font/ttf",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

function digestOf(script, roles) {
  const digest = createHash("sha256").update(fs.readFileSync(script));
  const staged = fs.readdirSync(roles).filter((name) => !name.startsWith("."));
  for (const role of staged.sort()) {
    for (const name of ["package.json", "package-lock.json"]) {
      digest.update(`${role}/${name}\0`).update(fs.readFileSync(path.join(roles, role, name)));
    }
  }
  return digest.digest("hex");
}

function adopt(fresh, kept) {
  fs.mkdirSync(kept, { recursive: true });
  for (const name of fs.readdirSync(fresh)) {
    const [from, to] = [path.join(fresh, name), path.join(kept, name)];
    if (name.startsWith("@")) {
      adopt(from, to);
    } else {
      fs.rmSync(to, { recursive: true, force: true });
      fs.renameSync(from, to);
    }
  }
}

/**
 * @param {string} root the folder of the mirror
 * @param {string} wanted the digest of what the mirror is built from
 * @param {function(string): void} fill builds a mirror into the folder it gets
 */
function renew(root, wanted, fill) {
  const mark = path.join(root, MARK);
  if (fs.existsSync(mark) && fs.readFileSync(mark, "utf8") === wanted) {
    return;
  }
  const fresh = `${root}.new`;
  fs.rmSync(fresh, { recursive: true, force: true });
  fill(fresh);
  fs.rmSync(mark, { force: true });
  adopt(path.join(fresh, "npm"), path.join(root, "npm"));
  fs.writeFileSync(mark, wanted);
  fs.rmSync(fresh, { recursive: true });
}

function fileFor(served, url) {
  try {
    const file = fs.realpathSync(path.join(served, decodeURIComponent(url.split("?")[0])));
    const inside = file.startsWith(served + path.sep);
    return inside && fs.statSync(file).isFile() ? file : null;
  } catch {
    return null;
  }
}

function serverOf(root) {
  const served = fs.realpathSync(root);
  return http.createServer((request, response) => {
    if (!["GET", "HEAD"].includes(request.method)) {
      response.writeHead(405, { Allow: "GET, HEAD" }).end();
      return;
    }
    const file = fileFor(served, request.url);
    if (!file || path.basename(file).startsWith(".")) {
      response.writeHead(404).end();
      return;
    }
    const { size, mtime } = fs.statSync(file);
    response.writeHead(200, {
      "Content-Length": size,
      "Content-Type": TYPES[path.extname(file)] || "application/octet-stream",
      "Last-Modified": mtime.toUTCString(),
    });
    if (request.method === "HEAD") {
      response.end();
      return;
    }
    pipeline(fs.createReadStream(file), response, () => {});
  });
}

function main([script, port], { CDN_WEB_ROOT, ROLES_DIR }) {
  if (!script || !port || !CDN_WEB_ROOT || !ROLES_DIR) {
    throw new Error("usage: CDN_WEB_ROOT=… ROLES_DIR=… serve_mirror.js BUILD_SCRIPT PORT");
  }
  renew(CDN_WEB_ROOT, digestOf(script, ROLES_DIR), (fresh) =>
    execFileSync("sh", [script], {
      env: { ...process.env, CDN_WEB_ROOT: fresh },
      stdio: "inherit",
    }),
  );
  const server = serverOf(CDN_WEB_ROOT);
  process.on("SIGTERM", () => server.close(() => process.exit(0)));
  server.listen(Number(port), () => {
    console.log(`serving ${CDN_WEB_ROOT} on ${server.address().port}`);
  });
}

module.exports = { digestOf, renew, serverOf };

if (require.main === module) {
  main(process.argv.slice(2), process.env);
}
