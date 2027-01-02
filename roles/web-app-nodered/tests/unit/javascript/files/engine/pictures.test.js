"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { PublicError } = require("../../../../../files/javascript/engine/http");
const { toJpeg } = require("../../../../../files/javascript/engine/pictures");

function painter(toFile) {
  const steps = [];
  const chain = {
    removeAlpha: () => (steps.push("removeAlpha"), chain),
    jpeg: (options) => (steps.push(options), chain),
    toFile: async (target) => {
      steps.push(target);
      await toFile?.();
    },
  };
  const sharp = (source, options) => (steps.push(source, options), chain);
  return { sharp, steps };
}

test("a picture becomes a JPEG without transparency, up to a size the memory can hold", async () => {
  const { sharp, steps } = painter();
  await toJpeg("/tmp/a.png", "/tmp/a.jpg", {}, sharp);
  assert.deepEqual(steps, ["/tmp/a.png", { limitInputPixels: 16_777_216 }, "removeAlpha", { quality: 90 }, "/tmp/a.jpg"]);
});

test("a file that is no picture fails for good and without its path", async () => {
  const { sharp } = painter(() => Promise.reject(new Error("/tmp/a.png: bad seek")));
  await assert.rejects(toJpeg("/tmp/a.png", "/tmp/a.jpg", {}, sharp), (error) => {
    assert.ok(error instanceof PublicError);
    assert.equal(error.transient, false);
    assert.doesNotMatch(error.message, /tmp/);
    return true;
  });
});
