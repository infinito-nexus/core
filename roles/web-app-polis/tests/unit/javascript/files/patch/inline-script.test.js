// covers: roles/web-app-polis/files/patch/inline-script.patch roles/web-app-polis/tests/unit/javascript/files/patch/_patched.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { patched, run } = require("./_patched");

test("the text of a conversation cannot leave the script that carries it", () => {
  const preloadData = { conversation: { topic: "</script><script>alert(1)</script> $' $&" } };
  const [, expression] = patched("inline-script.patch", "server/src/utils/file-fetcher.ts").match(
    /REPLACE_THIS_WITH_PRELOAD_DATA"',\n([\s\S]*?)\n\s*\)\n/,
  );
  const { replacement } = run(`const replacement = ${expression.trim()};`, { preloadData }, ["replacement"]);
  const page = "<script>PLACE</script>".replace("PLACE", replacement);
  assert.equal(page.match(/<\/?script/g).length, 2);
  assert.deepEqual(JSON.parse(page.slice("<script>".length, -"</script>".length)), preloadData);
});
