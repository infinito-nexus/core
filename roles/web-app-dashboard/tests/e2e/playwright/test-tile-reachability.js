// One parameterised test per role declared as a dashboard consumer in
// its meta/services.yml. The role list is emitted into
// DASHBOARD_TARGET_ROLES_JSON at deploy time by the env template via the
// `roles_with_service('dashboard')` Ansible filter, so this spec — and
// ONLY this spec — owns the per-role tile assertion. Other roles'
// personas no longer drive the dashboard click; they go straight to the
// app URL.

const { inflateRawSync } = require("node:zlib");
const { test, expect } = require("./fixtures/onion-test");
const { resolveTimeout } = require("./timeouts");
const { apiGetOnion, decodeDotenvJsonList, gotoOnion } = require("./personas");

const dashboardTargetRoles = decodeDotenvJsonList(
  process.env.DASHBOARD_TARGET_ROLES_JSON,
  "DASHBOARD_TARGET_ROLES_JSON"
);
// docs.<onion> ends with s.<onion>, so `a[href*="<domain>"]` picks the
// Documentation card for the web-app-yourls tile.
function tileSelector(canonicalDomain) {
  return ["http", "https"]
    .flatMap((scheme) => {
      const origin = `${scheme}://${canonicalDomain}`;
      return [
        `a[href="${origin}"]:visible`,
        `a[href^="${origin}/"]:visible`,
        `a[href^="${origin}?"]:visible`,
        `a[href^="${origin}#"]:visible`,
      ];
    })
    .join(", ");
}

/**
 * Args:
 *   rawUrl: a URL, possibly percent-encoded inside a `?iframe=` parameter.
 *   canonicalDomain: the host the URL must name.
 * Returns: true when that host carries the URL's own path, or the path of a
 *   URL nested in it (a `?iframe=` value, an SSO `redirect_uri`). A host that
 *   only ends with canonicalDomain does not match.
 */
function referencesHost(rawUrl, canonicalDomain) {
  let candidate = rawUrl || "";
  try {
    candidate = decodeURIComponent(candidate);
  } catch {
    candidate = rawUrl || "";
  }
  const escaped = canonicalDomain.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`//${escaped}(?=[/?#&]|$)`).test(candidate);
}

/**
 * Args:
 *   target: a DASHBOARD_TARGET_ROLES_JSON entry.
 * Returns: the host a browser opening the tile's URL lands on: handover_domain
 *   when the tile's vhost hands over to the canonical domain in another
 *   network, else canonical_domain.
 */
function landingDomain(target) {
  return target.handover_domain || target.canonical_domain;
}

/**
 * Args:
 *   dashboardUrl: the dashboard's own URL while a tile is embedded.
 * Returns: the host of its `?iframe=` value; empty when the parameter is absent
 *   or not a URL.
 */
function embeddedHost(dashboardUrl) {
  try {
    return new URL(new URL(dashboardUrl).searchParams.get("iframe") || "").host;
  } catch {
    return "";
  }
}

/**
 * Args:
 *   request: a request of the browser context.
 *   opener: the dashboard page the Tab button sits on.
 * Returns: true for a top-level navigation of a page other than opener. A
 *   navigation whose frame Playwright has not announced yet counts too: that is
 *   the first request of a new tab, and request.frame() throws for it.
 */
function isTabNavigation(request, opener) {
  if (!request.isNavigationRequest()) {
    return false;
  }
  let frame;
  try {
    frame = request.frame();
  } catch {
    return true;
  }
  return frame.page() !== opener && !frame.parentFrame();
}

/**
 * Args:
 *   context: the browser context the Tab button opens its tab in.
 *   opener: the dashboard page the Tab button sits on.
 * Returns: { hops, stop }: hops() lists every top-level navigation of the new
 *   tab as { url, status }, its redirect hops and the app's own login redirects
 *   included, until stop(); status stays null for a request that got no
 *   response, such as a refused connection or a failed DNS lookup.
 */
function recordTabNavigations(context, opener) {
  const hops = new Map();
  const onRequest = (request) => {
    if (isTabNavigation(request, opener)) {
      hops.set(request, { url: request.url(), status: null });
    }
  };
  const onResponse = (response) => {
    const hop = hops.get(response.request());
    if (hop) {
      hop.status = response.status();
    }
  };
  context.on("request", onRequest);
  context.on("response", onResponse);
  return {
    hops: () => [...hops.values()],
    stop: () => {
      context.off("request", onRequest);
      context.off("response", onResponse);
    },
  };
}

/**
 * Args:
 *   url: a URL a tab navigated to or landed on.
 * Returns: the URL the IdP sign-in request at url returns the visitor to: the
 *   redirect_uri of an OpenID Connect authorization request, or the
 *   AssertionConsumerServiceURL of a SAML AuthnRequest in the HTTP-Redirect
 *   binding; empty when url is neither.
 */
function signInReturnUrl(url) {
  const { searchParams } = new URL(url);
  if (["response_type", "client_id", "redirect_uri"].every((name) => searchParams.has(name))) {
    return searchParams.get("redirect_uri");
  }
  const samlRequest = searchParams.get("SAMLRequest");
  if (!samlRequest) {
    return "";
  }
  try {
    const authnRequest = inflateRawSync(Buffer.from(samlRequest, "base64")).toString("utf8");
    return (authnRequest.match(/\bAssertionConsumerServiceURL=["']([^"']+)["']/) || ["", ""])[1];
  } catch {
    return "";
  }
}

/**
 * Args:
 *   url: the URL a tab landed on.
 * Returns: true when it is an IdP sign-in request: an OpenID Connect
 *   authorization request or a SAML AuthnRequest.
 */
function isAuthorizationRequest(url) {
  return signInReturnUrl(url) !== "";
}

/**
 * Args:
 *   url: the URL a tab started on.
 *   hosts: the hosts the hand-off may return to.
 * Returns: true when url is an IdP sign-in request whose return URL is on one
 *   of hosts.
 */
function handsOffTo(url, hosts) {
  try {
    return hosts.includes(new URL(signInReturnUrl(url)).host);
  } catch {
    return false;
  }
}

/**
 * Args:
 *   hops: the new tab's top-level navigations, each { url, status }.
 *   landing: the URL the tab shows once its document loaded.
 *   host: the embedded host the Tab button opened.
 *   roleDomains: every domain the role behind the tile serves, such as the
 *     Synapse homeserver that signs Element's users in.
 *   acceptedCodes: the status codes the role behind the tile accepts at its
 *     host, its server.status_codes on top of the default, so a 4xx the role
 *     serves by design counts as an answer.
 * Returns: true when the last hop on host got a response below 400 or one of
 *   acceptedCodes, and the tab either lands on host, so that hop is the page it
 *   shows, or lands on an IdP authorization request elsewhere, the SSO
 *   hand-off. A tab with no hop on host passes only when it starts on an
 *   authorization request that returns to host or to another of roleDomains,
 *   gets a response below 400 and lands on an authorization request: the
 *   iframe already followed the role's login redirect, so the dashboard reopens
 *   that IdP page. A request without a response, a page of host that ends in an
 *   error status its role does not accept and a redirect that leaves host for
 *   anywhere but the IdP return false.
 */
function hostAnsweredTab(hops, landing, host, roleDomains, acceptedCodes) {
  const hostHops = hops.filter(({ url }) => new URL(url).host === host);
  const last = hostHops[hostHops.length - 1];
  if (!last) {
    const [first] = hops;
    return (
      Boolean(first) &&
      first.status !== null &&
      first.status < 400 &&
      handsOffTo(first.url, [host, ...roleDomains]) &&
      isAuthorizationRequest(landing)
    );
  }
  if (last.status === null || (last.status >= 400 && !acceptedCodes.includes(last.status))) {
    return false;
  }
  return new URL(landing).host === host || isAuthorizationRequest(landing);
}

async function findVisibleTile(page, canonicalDomain) {
  const tile = page.locator(tileSelector(canonicalDomain)).first();
  const visible = await tile.isVisible().catch(() => false);

  if (!visible) {
    // Tile may be hidden inside a collapsed Bootstrap dropdown / accordion.
    const triggers = page.locator(
      "[data-bs-toggle='dropdown'], [data-bs-toggle='collapse'], [aria-expanded='false']"
    );
    const triggerCount = await triggers.count().catch(() => 0);
    for (let i = 0; i < triggerCount; i++) {
      const t = triggers.nth(i);
      if (!(await t.isVisible().catch(() => false))) continue;
      await t.click({ timeout: resolveTimeout(1_000) }).catch(() => {});
    }
  }

  await expect(
    tile,
    `dashboard tile for ${canonicalDomain} MUST be visible`
  ).toBeVisible({ timeout: resolveTimeout(30_000) });
  return tile;
}

async function assertTileLoadsInIframe(page, target) {
  const tile = await findVisibleTile(page, target.canonical_domain);

  const href = await tile.getAttribute("href");
  expect(href, `tile for ${target.id} MUST carry an href`).toBeTruthy();
  expect(
    referencesHost(href, target.canonical_domain),
    `tile href MUST point at ${target.canonical_domain}, got ${href}`
  ).toBe(true);

  await tile.click();

  await expect
    .poll(() => referencesHost(page.url(), target.canonical_domain), {
      timeout: resolveTimeout(30_000),
      message: `Expected dashboard URL to embed ${target.canonical_domain} via ?iframe=... after clicking the ${target.id} tile`,
    })
    .toBe(true);

  const iframe = page.locator("#main iframe").first();
  await expect(
    iframe,
    `Expected #main iframe to be present after clicking the ${target.id} tile`
  ).toBeVisible({ timeout: resolveTimeout(30_000) });

  const iframeSrc = await iframe.getAttribute("src");
  expect(
    referencesHost(iframeSrc, target.canonical_domain),
    `Expected #main iframe src to point at ${target.canonical_domain}, got ${iframeSrc}`
  ).toBe(true);
}

async function assertTileNavigatesTopLevel(page, context, target) {
  const tile = await findVisibleTile(page, target.canonical_domain);

  const href = await tile.getAttribute("href");
  expect(href, `tile for ${target.id} MUST carry an href`).toBeTruthy();
  expect(
    referencesHost(href, target.canonical_domain),
    `tile href MUST point at ${target.canonical_domain}, got ${href}`
  ).toBe(true);

  const framingProbe = await apiGetOnion(
    page.request,
    target.canonical_url || `https://${target.canonical_domain}`,
    { ignoreHTTPSErrors: true }
  );
  const xFrameOptions = (framingProbe.headers()["x-frame-options"] || "").trim();
  expect(
    xFrameOptions,
    `iframe:false target ${target.id} must not send a framing-blocking X-Frame-Options (got "${xFrameOptions}"); fix the header or use iframe:true`
  ).toBe("");
  const cspHeader = framingProbe.headers()["content-security-policy"] || "";
  const frameAncestors = (cspHeader.match(/frame-ancestors([^;]*)/i) || ["", ""])[1].trim();
  if (frameAncestors) {
    expect(
      frameAncestors,
      `iframe:false target ${target.id} CSP frame-ancestors must permit the dashboard origin (got "${frameAncestors}")`
    ).toMatch(/\*|dashboard/i);
  }

  // iframe:false cards omit the `iframe-link` class, so clicking is a plain
  // anchor activation: it either navigates the top window in place or opens a
  // new tab (target=_blank). Either way the canonical domain must be reached
  // WITHOUT an embedded #main iframe, since SPAs like Keycloak's admin console
  // force a top-window redirect that would shatter the embed.
  const popupPromise = context
    .waitForEvent("page", { timeout: resolveTimeout(15_000) })
    .catch(() => null);
  await tile.click();
  const popup = await popupPromise;

  if (popup) {
    await popup
      .waitForLoadState("domcontentloaded", { timeout: resolveTimeout(30_000) })
      .catch(() => {});
    await expect
      .poll(() => referencesHost(popup.url(), landingDomain(target)), {
        timeout: resolveTimeout(30_000),
        message: `Expected the new tab to address ${landingDomain(target)} after clicking the ${target.id} tile`,
      })
      .toBe(true);
    await popup.close();
    return;
  }

  await expect
    .poll(() => referencesHost(page.url(), landingDomain(target)), {
      timeout: resolveTimeout(30_000),
      message: `Expected top-level navigation to ${landingDomain(target)} after clicking the ${target.id} tile`,
    })
    .toBe(true);

  await expect(
    page.locator("#main iframe"),
    `Expected NO #main iframe for the non-embeddable ${target.id} tile`
  ).toHaveCount(0);
}

async function assertTabButtonOpensNewTab(page, context, target) {
  // The Tab anchor carries no href (role=generic, not link) and its
  // textContent is "<icon>\n Tab\n" (a /^tab$/ RegExp never matches), so the
  // stable handle is its onclick=openIframeInNewTab().
  const tabButton = page
    .locator('nav.menu-header a[onclick*="openIframeInNewTab"]')
    .first();

  // Embedding a tile calls enterFullscreen(), which adds body.fullscreen.
  // default.css then collapses the header to max-height:0, so the Tab item
  // (and the Toggle control next to it) exist in the DOM but have a zero box
  // and read as not-visible; neither can be clicked while collapsed. Exit
  // fullscreen via the globally-exposed exitFullscreen() to restore the
  // header; it only clears ?fullscreen=, leaving ?iframe= set so
  // openIframeInNewTab() still pops the embedded URL.
  if (!(await tabButton.isVisible().catch(() => false))) {
    await page.evaluate(() => window.exitFullscreen && window.exitFullscreen());
  }

  await expect(
    tabButton,
    `Expected the dashboard header "Tab" button to be visible for the ${target.id} tile`
  ).toBeVisible({ timeout: resolveTimeout(30_000) });

  const expectedHost = target.handover_domain || embeddedHost(page.url()) || landingDomain(target);
  const tabNavigations = recordTabNavigations(context, page);
  try {
    const [popup] = await Promise.all([
      context.waitForEvent("page", { timeout: resolveTimeout(30_000) }),
      tabButton.click(),
    ]);

    await popup.waitForLoadState("domcontentloaded", { timeout: resolveTimeout(30_000) }).catch(() => {});
    // An app may answer the anonymous tab with an interstitial page whose script
    // redirects on to its login, e.g. Jenkins' 403 to /securityRealm/commenceLogin,
    // so domcontentloaded can fire while that redirect is still in flight.
    await expect(() => {
      const landing = popup.url();
      const hops = tabNavigations.hops();
      const walked = hops.map(({ url, status }) => `${url} (${status === null ? "no response" : status})`).join(" -> ");
      expect(
        hostAnsweredTab(hops, landing, expectedHost, target.domains, target.status_codes),
        `Expected the embedded ${expectedHost} to answer the new tab, it navigated ${walked || "nowhere"} and landed on ${landing}`
      ).toBe(true);
    }).toPass({ timeout: resolveTimeout(30_000) });
    await popup.close();
  } finally {
    tabNavigations.stop();
  }
}

exports.register = function (shared) {
  for (const target of dashboardTargetRoles) {
    // iframe defaults to true so existing embeddable cards keep the original
    // assertion; only targets that explicitly opt out (services.dashboard.iframe
    // === false, e.g. web-app-keycloak) take the top-level-navigation branch.
    const embeddable = target.iframe !== false;
    if (embeddable) {
      test(`dashboard tile for ${target.id} embeds ${target.canonical_domain} in iframe and opens it in a new tab`, async ({ page, context }) => {
        await gotoOnion(page, "/", { waitUntil: "domcontentloaded" });
        await shared.waitForDashboardReady(page);
        await shared.revealCard(page, target.id);
        await assertTileLoadsInIframe(page, target);
        await shared.expectFrameLoaded(page, target.canonical_domain);
        await assertTabButtonOpensNewTab(page, context, target);
      });
    } else {
      test(`dashboard tile for ${target.id} opens ${target.canonical_domain} via top-level navigation`, async ({ page, context }) => {
        await gotoOnion(page, "/", { waitUntil: "domcontentloaded" });
        await shared.waitForDashboardReady(page);
        await shared.revealCard(page, target.id);
        await assertTileNavigatesTopLevel(page, context, target);
      });
    }
  }
};
