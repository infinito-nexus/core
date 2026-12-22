const codeFlow = require("./code-flow");
const env = require("./env");
const onion = require("./onion");
const tls = require("./tls");
const keycloak = require("./keycloak");
const lam = require("./lam");
const mapache = require("./mapache");
const logout = require("./logout");
const landing = require("./landing");
const csp = require("./csp");
const interaction = require("./interaction");
const dotenv = require("./dotenv");
const dom = require("./dom");
const seaweedfs = require("./seaweedfs");
const mailbox = require("./mailbox");
const ldap = require("./ldap");
const forgedIdentity = require("./forged-identity");

module.exports = {
  ...codeFlow,
  ...env,
  ...onion,
  ...tls,
  ...keycloak,
  ...lam,
  ...mapache,
  ...logout,
  ...landing,
  ...csp,
  ...interaction,
  ...dotenv,
  ...dom,
  ...seaweedfs,
  ...mailbox,
  ...ldap,
  ...forgedIdentity,
};
