const { codeFlowTokens, normalizeBaseUrl, requireDotenvValue } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const CREDENTIALS =
  /<AccessKeyId>([^<]+)<\/AccessKeyId>[\s\S]*?<SecretAccessKey>([^<]+)<\/SecretAccessKey>[\s\S]*?<SessionToken>([^<]+)<\/SessionToken>/;

/**
 * Args:
 *   browser: the Playwright browser; the sign-in gets a Keycloak session of its own.
 *   request: a Playwright APIRequestContext.
 *   user: `{ username, password }` of the user that signs in to the client MinIO trusts.
 *   scope: the requested scopes, separated by spaces.
 *
 * Returns:
 *   `{ status, body, creds }`: MinIO's STS answer to the user's id_token and the credentials in it, null when it holds none.
 */
async function stsCredentials(browser, request, user, scope) {
  const login = {
    issuer: requireDotenvValue(process.env.OIDC_ISSUER_URL, "OIDC_ISSUER_URL"),
    clientId: requireDotenvValue(process.env.OIDC_CLIENT_ID, "OIDC_CLIENT_ID"),
    secret: requireDotenvValue(process.env.OIDC_CLIENT_SECRET, "OIDC_CLIENT_SECRET"),
    redirectUri: `${normalizeBaseUrl(process.env.MINIO_CONSOLE_URL)}/oauth_callback`,
  };
  const { id_token: idToken } = await codeFlowTokens(browser, login, user, scope);
  const response = await request.post(`${normalizeBaseUrl(process.env.MINIO_API_URL)}/`, {
    params: {
      Action: "AssumeRoleWithWebIdentity",
      Version: "2011-06-15",
      WebIdentityToken: idToken,
      DurationSeconds: "900",
    },
    failOnStatusCode: false,
    timeout: resolveTimeout(30_000),
  });
  const body = await response.text();
  const match = CREDENTIALS.exec(body);
  return {
    status: response.status(),
    body,
    creds: match && { accessKey: match[1], secretKey: match[2], sessionToken: match[3] },
  };
}

module.exports = { stsCredentials };
