"use strict";

const { createHmac, timingSafeEqual } = require("node:crypto");
const { transient } = require("./retry");

const REDIRECTS = [302, 303, 307];
const NEVER_LEFT = ["ECONNREFUSED", "EAI_AGAIN", "EHOSTUNREACH", "ENETUNREACH", "ENOTFOUND", "UND_ERR_CONNECT_TIMEOUT"];

class PublicError extends Error {}

/** `refused` tells that the request surely changed nothing on the other side, so a second one repeats nothing. */
class RequestError extends PublicError {
  constructor(method, address, status, headers, reason) {
    super(`${method} ${address} ${status === null ? `gave no answer (${reason})` : `answered ${status}`}`);
    this.name = "RequestError";
    this.status = status;
    this.headers = headers;
    this.transient = transient(status);
    this.refused = status === null ? NEVER_LEFT.includes(reason) : status < 500;
  }
}

/**
 * @param {string} url
 * @param {object} [options]
 * @param {string} [options.method]
 * @param {Record<string, string>} [options.headers]
 * @param {unknown} [options.json] sent as the JSON body
 * @param {BodyInit} [options.body] sent as it is
 * @param {boolean} [options.forward] goes on to the address of one redirect, without the headers of
 *   the first request, because the other address must not get its credentials
 * @param {boolean} [options.secretPath] the path holds a credential, so an error names the server alone
 * @param {number} [options.timeoutSeconds] how long the other side may take to answer
 * @param {typeof fetch} [options.fetch]
 * @returns {Promise<{status: number, headers: Record<string, string>, bytes: Buffer, text: string, json: any}>}
 * @throws {RequestError} for every answer that is no success; its text stands in `answer` alone, because it can hold personal data
 */
async function request(
  url,
  { method = "GET", headers = {}, json, body, forward = false, secretPath = false, timeoutSeconds = 30, fetch: send = fetch } = {},
) {
  const { origin, pathname } = new URL(url);
  const address = secretPath ? origin : `${origin}${pathname}`;
  const sent = json === undefined ? { body } : { body: JSON.stringify(json) };
  const kind = json === undefined ? {} : { "Content-Type": "application/json" };
  let response;
  let bytes;
  try {
    response = await send(url, {
      method,
      headers: { Accept: "application/json", ...kind, ...headers },
      signal: AbortSignal.timeout(timeoutSeconds * 1000),
      redirect: forward ? "manual" : "error",
      ...sent,
    });
    bytes = Buffer.from(await response.arrayBuffer());
  } catch (error) {
    throw new RequestError(method, address, null, {}, error.cause?.code || error.name);
  }
  const answer = { status: response.status, headers: Object.fromEntries(response.headers), bytes };
  if (forward && REDIRECTS.includes(answer.status) && answer.headers.location) {
    return request(new URL(answer.headers.location, url).href, { headers: { Accept: "*/*" }, secretPath, timeoutSeconds, fetch: send });
  }
  if (!response.ok) {
    throw Object.assign(new RequestError(method, address, answer.status, answer.headers, ""), { answer: bytes.toString("utf8") });
  }
  const text = bytes.toString("utf8");
  const typed = String(answer.headers["content-type"] || "").includes("json");
  return { ...answer, text, json: typed && text ? JSON.parse(text) : null };
}

/**
 * @param {object} options
 * @param {string} options.algorithm of the HMAC
 * @param {string} options.secret
 * @param {Buffer} options.body as it came over the wire
 * @param {string} options.signature hexadecimal, as the sender gave it
 * @returns {boolean}
 */
function signed({ algorithm, secret, body, signature }) {
  if (!secret || !signature) {
    return false;
  }
  const expected = createHmac(algorithm, secret).update(body).digest("hex");
  const given = Buffer.from(String(signature));
  return given.length === expected.length && timingSafeEqual(given, Buffer.from(expected));
}

module.exports = { PublicError, RequestError, request, signed };
