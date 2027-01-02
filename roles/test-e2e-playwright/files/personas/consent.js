const { decodeDotenvQuotedValue } = require("./utils/dotenv");

const ANSWER = "playwright~statistics=1~preferences=1~seen=1~ai=1";

/**
 * Args:
 *   raw: the LEGAL_CHECK_JSON the harness renders, empty without web-svc-legal.
 *
 * Returns:
 *   The consent cookies of a visitor who allowed statistics and comfort
 *   settings and dismissed the notice on AI systems, one per base domain of
 *   the run.
 */
function answeredCookies(raw) {
  const decoded = decodeDotenvQuotedValue(raw || "");
  if (!decoded) return [];
  const { name, domains } = JSON.parse(decoded).consent_cookie;
  return domains.map((domain) => ({
    name,
    value: ANSWER,
    domain: `.${domain}`,
    path: "/",
    expires: -1,
    httpOnly: false,
    secure: false,
    sameSite: "Lax",
  }));
}

/**
 * Args:
 *   context: the browser context that loses every cookie but the answer to
 *     the consent popup.
 */
async function forgetSessions(context) {
  await context.clearCookies();
  const answered = answeredCookies(process.env.LEGAL_CHECK_JSON);
  if (answered.length > 0) await context.addCookies(answered);
}

module.exports = { answeredCookies, forgetSessions };
