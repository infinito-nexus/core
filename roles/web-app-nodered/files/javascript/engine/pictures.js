"use strict";

const { PublicError } = require("./http");

const MAX_PIXELS = 4096 * 4096;

/**
 * @param {string} source path of a picture
 * @param {string} target path of the JPEG
 * @param {{quality?: number}} [options]
 * @param {Function} [sharp]
 */
async function toJpeg(source, target, { quality = 90 } = {}, sharp = require("sharp")) {
  try {
    await sharp(source, { limitInputPixels: MAX_PIXELS }).removeAlpha().jpeg({ quality }).toFile(target);
  } catch {
    const reason = `The picture cannot be turned into JPEG: it is broken, of an unknown kind or has more than ${MAX_PIXELS} pixels`;
    throw Object.assign(new PublicError(reason), { transient: false });
  }
}

module.exports = { toJpeg };
