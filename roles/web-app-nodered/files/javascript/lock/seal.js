"use strict";

const { createCipheriv, createDecipheriv, createHmac, randomBytes } = require("node:crypto");

const CIPHER = "aes-256-gcm";
const NONCE_BYTES = 12;
const TAG_BYTES = 16;

const keyOf = (secret) => createHmac("sha256", secret).update("lock").digest();

/**
 * @param {string} secret
 * @param {any} value
 * @returns {string} the value as JSON, encrypted
 */
function seal(secret, value) {
  const nonce = randomBytes(NONCE_BYTES);
  const cipher = createCipheriv(CIPHER, keyOf(secret), nonce);
  const body = Buffer.concat([cipher.update(JSON.stringify(value), "utf8"), cipher.final()]);
  return Buffer.concat([nonce, cipher.getAuthTag(), body]).toString("base64");
}

/**
 * @param {string} secret
 * @param {string} text
 * @returns {any} what was sealed
 * @throws {Error} when the text was sealed with another secret or changed since
 */
function unseal(secret, text) {
  const bytes = Buffer.from(text, "base64");
  const decipher = createDecipheriv(CIPHER, keyOf(secret), bytes.subarray(0, NONCE_BYTES));
  decipher.setAuthTag(bytes.subarray(NONCE_BYTES, NONCE_BYTES + TAG_BYTES));
  const body = Buffer.concat([decipher.update(bytes.subarray(NONCE_BYTES + TAG_BYTES)), decipher.final()]);
  return JSON.parse(body.toString("utf8"));
}

module.exports = { seal, unseal };
