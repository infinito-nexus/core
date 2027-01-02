const test = require("node:test");

test("leaves a timer running", () => {
  setInterval(() => {}, 1000);
});
