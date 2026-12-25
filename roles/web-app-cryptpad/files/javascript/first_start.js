const { randomBytes } = require("node:crypto");
const { existsSync, mkdirSync, renameSync, writeFileSync } = require("node:fs");
const { decreePath } = require("./config.js");

const file = `${decreePath}/decree.ndjson`;

if (!existsSync(file)) {
  const decrees = [
    ["SET_BEARER_SECRET", [randomBytes(32).toString("base64")]],
    ["RESTRICT_REGISTRATION", [true]],
  ];
  mkdirSync(decreePath, { recursive: true });
  writeFileSync(`${file}.new`, decrees.map((decree) => `${JSON.stringify([...decree, "INTERNAL", Date.now()])}\n`).join(""));
  renameSync(`${file}.new`, file);
}
