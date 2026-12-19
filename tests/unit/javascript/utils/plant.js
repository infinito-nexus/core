const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

/**
 * Args:
 *   file: absolute path of the file to plant into.
 *   old: text the file holds exactly once.
 *   replacement: its replacement.
 *
 * Returns:
 *   The path of a copy of the file with `old` replaced, under the same name in
 *   a fresh temporary directory, for a negative control.
 */
function plantedCopy(file, old, replacement) {
  const source = fs.readFileSync(file, "utf8");
  assert.equal(source.split(old).length, 2, `the plant ${old} must occur exactly once in ${path.basename(file)}`);
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "plant-"));
  const copy = path.join(directory, path.basename(file));
  fs.writeFileSync(copy, source.replace(old, replacement));
  return copy;
}

module.exports = { plantedCopy };
