const { test, expect } = require("./fixtures/onion-test");

const {
  gotoOnion,
  normalizeBaseUrl,
  requireDotenvValue,
} = require("./personas");

const cdnBaseUrl = normalizeBaseUrl(requireDotenvValue(process.env.CDN_BASE_URL, "CDN_BASE_URL"));
const sharedCssPrefix = `${cdnBaseUrl.replace(/\/$/, "")}/_shared/css`;

async function getComputedStyleProperty(locator, propertyName) {
  return locator.evaluate(
    (element, requestedProperty) => window.getComputedStyle(element).getPropertyValue(requestedProperty),
    propertyName
  );
}

async function expectDashboardCssEffects(page) {
  const cards = page.locator(".card");

  if ((await cards.count().catch(() => 0)) > 0) {
    const foreign = await cards.evaluateAll((elements, tokens) => {
      const grounds = () => elements.map((element) => window.getComputedStyle(element).backgroundColor);
      const shared = grounds();
      tokens.forEach((token) => document.documentElement.style.setProperty(token, "rgb(1, 2, 3)"));
      const repainted = grounds();
      return shared.filter((ground, index) => ground === "rgba(0, 0, 0, 0)" || ground === repainted[index]);
    }, ["--design-primary", "--design-surface-1", "--design-surface-2"]);
    expect(foreign, "Expected every dashboard card to mix its ground from the shared design tokens").toEqual([]);
    return;
  }

  const navbarToggler = page.locator(".navbar-toggler").first();

  if ((await navbarToggler.count().catch(() => 0)) > 0) {
    const backgroundColor = await getComputedStyleProperty(navbarToggler, "background-color");
    expect(
      backgroundColor,
      "Expected the dashboard navbar toggler to receive the role-local background color override"
    ).not.toBe("rgba(0, 0, 0, 0)");
    return;
  }

  throw new Error("Expected a dashboard element that demonstrates the role-local CSS to be present");
}

exports.register = function (shared) {
  test("dashboard injects shared CSS assets when css service is enabled", async ({ page }) => {
    shared.skipUnlessServiceEnabled("design");

    const diagnostics = shared.attachDiagnostics(page);
    const documentResponse = await gotoOnion(page, "/");
    expect(documentResponse.status()).toBeLessThan(400);

    const documentHtml = await documentResponse.text();
    await shared.waitForDashboardReady(page);
    await shared.waitForResourceResponse(diagnostics.responses, "/_shared/css/default.css", "shared default CSS");
    await shared.waitForResourceResponse(diagnostics.responses, "/_shared/css/bootstrap.css", "shared bootstrap CSS");

    expect(documentHtml).toContain(sharedCssPrefix);
    expect(documentHtml).toContain(`${sharedCssPrefix}/default.css`);
    expect(documentHtml).toContain(`${sharedCssPrefix}/bootstrap.css`);
    expect(
      await page.evaluate(
        () => document.head.querySelector('link[rel="stylesheet"], style')?.getAttribute("href") ?? "",
      ),
      "the shared cascade layer must be declared before every stylesheet of the app",
    ).toContain("/_shared/css/layer.css");
    await expectDashboardCssEffects(page);
  });
};
