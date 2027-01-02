const { CRYPTPAD_OIDC_ISSUER, CRYPTPAD_OIDC_CLIENT_ID, CRYPTPAD_OIDC_CLIENT_SECRET } = process.env;
const enabled = CRYPTPAD_OIDC_ISSUER !== undefined;

module.exports = {
  enabled,
  enforced: enabled,
  cpPassword: true,
  forceCpPassword: true,
  list: enabled
    ? [
        {
          name: "keycloak",
          type: "oidc",
          url: CRYPTPAD_OIDC_ISSUER,
          client_id: CRYPTPAD_OIDC_CLIENT_ID,
          client_secret: CRYPTPAD_OIDC_CLIENT_SECRET,
          id_token_alg: "RS256",
          username_scope: "profile",
          username_claim: "preferred_username",
          use_pkce: true,
          use_nonce: true,
        },
      ]
    : [],
};
