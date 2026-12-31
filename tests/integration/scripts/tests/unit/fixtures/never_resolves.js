const test = require("node:test");

test("finishes", () => {});
test("waits for ever", () => new Promise(() => setInterval(() => {}, 1000)));
