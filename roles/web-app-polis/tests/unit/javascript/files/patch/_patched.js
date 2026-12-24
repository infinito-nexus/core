const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { stripTypeScriptTypes } = require("node:module");

const PATCHES = path.join(__dirname, "..", "..", "..", "..", "..", "files", "patch");

/**
 * Args:
 *   patch: the file name of a patch of the role.
 *   file: the path of a file the patch changes.
 *
 * Returns:
 *   The lines of the file that the patch shows, as they are after it.
 */
function patched(patch, file) {
  const [, section] = fs.readFileSync(path.join(PATCHES, patch), "utf8").split(`+++ b/${file}\n`);
  return section
    .split(/^--- /m)[0]
    .split("\n")
    .filter((line) => /^[ +]/.test(line))
    .map((line) => line.slice(1))
    .join("\n");
}

/**
 * Args:
 *   source: the source, with the names of its imports free.
 *   sandbox: the values of these names.
 *   exported: the names to return.
 *
 * Returns:
 *   The named functions and values.
 */
function run(source, sandbox, exported) {
  const script = stripTypeScriptTypes(source).replace(/^(import|export) [^;]*;$/gm, "");
  return vm.runInNewContext(`${script}\n;({ ${exported.join(", ")} })`, sandbox);
}

module.exports = { patched, run };
