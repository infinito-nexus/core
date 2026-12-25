const { test, expect } = require("@playwright/test");

const { resolveTimeout } = require("./timeouts");

exports.register = function (shared) {
  const { env } = shared;

  test("library: without the operator's leave RomM cannot change the game folder", async ({ page }) => {
    test.skip(env.uploads, "LIBRARY_UPLOADS_ENABLED=true: this variant allows uploads");
    test.setTimeout(resolveTimeout(120_000)); // the sign-in through Keycloak
    await shared.signIn(page, shared.administrator);

    const known = await shared.platformIds(page);
    try {
      const created = await shared.api(page, "POST", "/platforms", { fs_slug: `read-only-probe-${Date.now()}` });
      expect(created.status(), "the file system, not a missing right, must stop a new platform folder").toBe(500);
    } finally {
      await shared
        .withDeadline(shared.removeNewPlatforms(page, known))
        .catch((error) => console.warn(`the platform of the test stays in the library: ${error.message}`));
    }
  });
};
