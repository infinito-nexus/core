"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");

const { failedItems } = require("../../../../../files/javascript/engine/mail");

test("one mail names every failed item and remembers which ones", () => {
  const items = [
    { key: "story:1", revision: "4", tries: 3, error: "PATCH https://app.example/1 answered 422" },
    { key: "story:2", revision: "7", tries: 1, error: "PATCH https://app.example/2 answered 403" },
  ];
  const mail = failedItems("a-b", items, { from: "f@x", to: "t@x" }, ["a@x", "t@x"]);
  const named = [{ key: "story:1", revision: "4" }, { key: "story:2", revision: "7" }];
  assert.deepEqual([mail.from, mail.to, mail.infinito], ["f@x", "t@x, a@x", { sync: "a-b", items: named }]);
  items.forEach(({ key, error }) => assert.ok(mail.payload.includes(`${key}: ${error}`)));
});
