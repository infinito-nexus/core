const test = require("node:test");
const assert = require("node:assert/strict");

const { askedSuites, suiteGaps } = require("./suite-gates");

const SPEC = "test-workspace-runners.js";
const SUITE = "workspace-runners";

test("every suite a runner test asks for is declared and the reverse", async () => {
  const asked = await askedSuites(SPEC, (part) => part);
  assert.deepEqual(suiteGaps(SUITE, asked), { undeclared: [], unasked: [] });
});

test("negative control: a runner test that asks for an undeclared part is reported", async () => {
  const asked = await askedSuites(SPEC, (part) => (part === "7" ? "99" : part));
  assert.deepEqual(suiteGaps(SUITE, asked), { undeclared: [`${SUITE}-99`], unasked: [`${SUITE}-7`] });
});
