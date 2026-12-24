const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const SCRIPT = path.resolve(__dirname, "../../../../files/javascript/javascript.js");
const ZOD_READS_ITS_CONFIG = "globalThis.__zod_globalConfig ?? (globalThis.__zod_globalConfig = {})";

test("zod finds the switch that keeps it from probing for eval", () => {
  const page = vm.createContext({});
  page.window = page;
  vm.runInContext(fs.readFileSync(SCRIPT, "utf8"), page);
  assert.equal(vm.runInContext(`(${ZOD_READS_ITS_CONFIG}).jitless`, page), true);
});
