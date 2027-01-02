"use strict";

const TYPES = {
  avif: "image/avif",
  gif: "image/gif",
  heic: "image/heic",
  heif: "image/heif",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
  mov: "video/quicktime",
  mp4: "video/mp4",
  m4v: "video/mp4",
  webm: "video/webm",
  flac: "audio/flac",
  m4a: "audio/mp4",
  mp3: "audio/mpeg",
  ogg: "audio/ogg",
  oga: "audio/ogg",
  opus: "audio/opus",
  wav: "audio/x-wav",
};
const TYPES_OF_KINDS = { image: "image/jpeg", gifv: "video/mp4", video: "video/mp4", audio: "audio/mpeg" };

/**
 * @param {{url?: string, type?: string}} attachment of a post of Mastodon or Pixelfed
 * @returns {string} its MIME type, by the ending of its address first
 */
function typeOf({ url, type }) {
  const [, ending = ""] = /\.([a-z0-9]+)$/.exec((url || "").split(/[?#]/, 1)[0].toLowerCase()) ?? [];
  return TYPES[ending] ?? TYPES_OF_KINDS[type] ?? "application/octet-stream";
}

/** @returns {string} the usual ending of a file of this type with its dot, empty for an unknown type */
function endingOf(mime) {
  const ending = Object.keys(TYPES).find((name) => TYPES[name] === mime);
  return ending ? `.${ending}` : "";
}

module.exports = { endingOf, typeOf };
