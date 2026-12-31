/**
 * Input:
 *   the globals that lookup('http_request_program') puts before this program
 *   BODY_B64      base64 of the JSON request body; an empty body sends none
 *   HEADERS_B64   base64 of a JSON object of extra request headers
 *
 * Environment:
 *   HTTP_METHOD   request method
 *   HTTP_URL      absolute http:// URL
 *   HTTP_TIMEOUT  seconds per attempt, a positive integer; empty waits 60
 *
 * Output:
 *   {"status": int, "content_type": str, "content": str} on stdout. An
 *   HTTP error status is an answer; a connection failure exits non-zero.
 */

const http = require("node:http");
const https = require("node:https");

const CLIENTS = { "http:": http, "https:": https };
const CONTENT_HEADERS = ["content-length", "content-type"];
const MAX_VISITS = 4;
const MAX_TARGETS = 10;

function decoded(name) {
  return Buffer.from(globalThis[name], "base64").toString("utf8");
}

function seconds(given) {
  if (!given) {
    return 60;
  }
  if (!/^\d+$/.test(given) || Number(given) === 0) {
    throw new Error(`HTTP_TIMEOUT must be a positive integer, got '${given}'`);
  }
  return Number(given);
}

function send({ url, method, headers, body }, timeout) {
  return new Promise((resolve, reject) => {
    const request = CLIENTS[url.protocol].request(url, {
      agent: false,
      headers: { "Accept-Encoding": "identity", ...headers },
      method,
      timeout: timeout * 1000,
    });
    request.on("timeout", () => request.destroy(new Error("timed out")));
    request.on("error", reject);
    request.on("response", (response) => {
      const parts = [];
      response.on("data", (part) => parts.push(part));
      response.on("error", reject);
      response.on("end", () => {
        resolve({
          status: response.statusCode,
          headers: response.headers,
          content: Buffer.concat(parts).toString("utf8"),
        });
      });
    });
    request.end(body);
  });
}

function redirected(asked, answer) {
  const { status, headers } = answer;
  const reads = ["GET", "HEAD"].includes(asked.method);
  const follows =
    ([301, 302, 303].includes(status) && (reads || asked.method === "POST")) ||
    ([307, 308].includes(status) && reads);
  if (!follows || !headers.location) {
    return null;
  }
  const url = new URL(headers.location, asked.url);
  if (!(url.protocol in CLIENTS)) {
    return null;
  }
  return {
    url,
    method: asked.method === "HEAD" ? "HEAD" : "GET",
    headers: Object.fromEntries(
      Object.entries(asked.headers).filter(
        ([name]) => !CONTENT_HEADERS.includes(name.toLowerCase()),
      ),
    ),
  };
}

function requested() {
  const { HTTP_METHOD: method, HTTP_URL: url } = process.env;
  if (!method || !url) {
    throw new Error("HTTP_METHOD and HTTP_URL are required");
  }
  const body = decoded("BODY_B64");
  const sent = body
    ? {
        "Content-Length": Buffer.byteLength(body),
        "Content-Type": "application/json",
      }
    : {};
  return {
    url: new URL(url),
    method,
    headers: { ...sent, ...JSON.parse(decoded("HEADERS_B64")) },
    body: body || undefined,
  };
}

async function main() {
  const timeout = seconds(process.env.HTTP_TIMEOUT);
  let asked = requested();
  let answer = await send(asked, timeout);
  const visits = new Map();
  for (;;) {
    asked = redirected(asked, answer);
    const visited = visits.get(asked?.url.href) ?? 0;
    if (!asked || visited >= MAX_VISITS || visits.size >= MAX_TARGETS) {
      break;
    }
    visits.set(asked.url.href, visited + 1);
    answer = await send(asked, timeout);
  }
  process.stdout.write(
    JSON.stringify({
      status: answer.status,
      content_type: answer.headers["content-type"] ?? "",
      content: answer.content,
    }),
  );
}

main();
