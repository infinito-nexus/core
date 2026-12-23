const { test, expect } = require("@playwright/test");

const { collectBucketObjects, decodeDotenvQuotedValue, seaweedfsEnv } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { isOnionTarget } = require("./timeouts");

const DESIGN_LOGO_OBJECT = /(^|\/)logo\/infinito\/logo-[0-9a-f]{12}\.svg$/;

test.use({ ignoreHTTPSErrors: true });

test("seaweedfs: the corporate logo Magento writes to its media storage lands in the SeaweedFS bucket", async ({ page }) => {
  test.skip(isOnionTarget(), "the SeaweedFS S3 API is not a Tor surface on an onion node");
  skipUnlessServiceEnabled("seaweedfs");
  skipUnlessServiceEnabled("design");
  test.skip(
    !decodeDotenvQuotedValue(process.env.DESIGN_LOGO_URL || ""),
    "the design service ships no logo, so files/php/design.php writes no media file",
  );

  const env = seaweedfsEnv();
  expect(env.s3Url, "SEAWEEDFS_S3_URL must be set").toBeTruthy();
  expect(env.bucket, "SEAWEEDFS_APP_BUCKET must be set").toBeTruthy();

  const keys = [...(await collectBucketObjects(page.request, env)).keys()];
  expect(
    keys.filter((key) => DESIGN_LOGO_OBJECT.test(key)),
    `files/php/design.php writes the logo through Magento's media directory, which remote storage maps onto the bucket '${env.bucket}' (objects: ${keys.length})`,
  ).not.toHaveLength(0);
});
