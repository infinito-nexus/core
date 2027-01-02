"use strict";

const { setTimeout } = require("node:timers/promises");

const { connect } = require("./database");
const { PublicError, request, signed } = require("./http");
const { toJpeg } = require("./pictures");
const { delay } = require("./retry");
const { RefusedError, download, upload } = require("./transfer");

/** @param {number} seconds */
const sleep = (seconds) => setTimeout(seconds * 1000);

module.exports = { PublicError, RefusedError, connect, delay, download, request, signed, sleep, toJpeg, upload };
