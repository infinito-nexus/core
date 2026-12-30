const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));

const SHARED = path.join(PROJECT_ROOT, "roles/web-app-semaphore/tests/e2e/playwright/_shared.js");

/**
 * Args:
 *   file: the helper module to load, `SHARED` or a planted copy of it.
 *   names: names of its top-level functions and constants to return.
 *   globals: the context's global object.
 *
 * Returns:
 *   An object holding each named function or constant.
 */
function loadShared(file, names, globals) {
  return loadInternals(
    file,
    names,
    {
      "@playwright/test": { test: () => {}, expect: () => ({}) },
      "./timeouts": { resolveTimeout: (ms) => ms },
      "./personas": new Proxy({ requireDotenvValue: () => "[]" }, { get: (stubs, name) => stubs[name] ?? (() => undefined) }),
    },
    globals,
  );
}

module.exports = { SHARED, loadShared };
