#!/bin/bash
# Param: stdin  line 1 the admin password, line 2 the LDAP bind password,
#               line 3 the OIDC client secret (empty when the feature is off)
# Param: JELLYFIN_PHASE  directory: write the settings of the directory plugin, print "restart" while it is installed
#                        install: finish the wizard, install the plugins
#                        configure: set up the sign-in, once the plugins are loaded
set -euo pipefail

IFS= read -r JELLYFIN_ADMIN_PASSWORD
IFS= read -r JELLYFIN_LDAP_BIND_PASSWORD
IFS= read -r JELLYFIN_OIDC_CLIENT_SECRET
: "${JELLYFIN_ADMIN_PASSWORD:?the admin password arrives on stdin}"
if [ "${JELLYFIN_LDAP_PLUGIN_ENABLED}" = "true" ]; then : "${JELLYFIN_LDAP_BIND_PASSWORD:?the LDAP bind password arrives on stdin}"; fi
if [ "${JELLYFIN_SSO_ENABLED}" = "true" ]; then : "${JELLYFIN_OIDC_CLIENT_SECRET:?the OIDC client secret arrives on stdin}"; fi

API="${JELLYFIN_API}"
CT="${JELLYFIN_CT}"
CURL="container exec -i ${CT} curl --connect-timeout 5 --max-time 30"
HOST_CURL="curl --connect-timeout 5 --max-time 30"
PHASE="${JELLYFIN_PHASE}"
CLIENT_HDR='X-Emby-Authorization: MediaBrowser Client="infinito", Device="ansible", DeviceId="infinito-deploy", Version="1.0.0"'

log() { echo "[jellyfin-auth] $*"; }

json_escape() {
  local value="${1//\\/\\\\}"
  printf '%s' "${value//\"/\\\"}"
}

post_json() {
  local url="$1" body="$2"
  shift 2
  printf '%s' "${body}" | ${CURL} -fsS -X POST "${url}" -H "Content-Type: application/json" "$@" --data-binary @-
}

AUTH_HEADER_FILE=""
use_token() {
  if [ -z "${AUTH_HEADER_FILE}" ]; then
    AUTH_HEADER_FILE="$(container exec "${CT}" mktemp)" || return 1
  fi
  printf 'Authorization: MediaBrowser Token="%s"\n' "$1" \
    | container exec -i "${CT}" sh -c "cat > ${AUTH_HEADER_FILE}"
}
trap '[ -z "${AUTH_HEADER_FILE}" ] || container exec "${CT}" rm -f "${AUTH_HEADER_FILE}" >/dev/null 2>&1 || true' EXIT  # nocheck: shell-or-true -- best-effort removal of a temp file; the container may already be gone

wait_up() {
  for _ in $(seq 1 60); do
    ${CURL} -fsS -o /dev/null "${API}/Branding/Configuration" && return 0
    sleep 5
  done
  log "Jellyfin did not become ready at ${API}"; return 1
}

complete_wizard() {
  ${CURL} -fsS -X POST "${API}/Startup/Configuration" -H "Content-Type: application/json" -H "${CLIENT_HDR}" \
    -d '{"UICulture":"en-US","MetadataCountryCode":"US","PreferredMetadataLanguage":"en"}' >/dev/null \
    && ${CURL} -fsS "${API}/Startup/User" -H "${CLIENT_HDR}" >/dev/null \
    && post_json "${API}/Startup/User" \
    "{\"Name\":\"$(json_escape "${JELLYFIN_ADMIN_USERNAME}")\",\"Password\":\"$(json_escape "${JELLYFIN_ADMIN_PASSWORD}")\"}" \
    -H "${CLIENT_HDR}" >/dev/null \
    && ${CURL} -fsS -X POST "${API}/Startup/RemoteAccess" -H "Content-Type: application/json" -H "${CLIENT_HDR}" \
    -d '{"EnableRemoteAccess":true,"EnableAutomaticPortMapping":false}' >/dev/null \
    && ${CURL} -fsS -X POST "${API}/Startup/Complete" -H "${CLIENT_HDR}" >/dev/null
}

wizard_completed() {
  [[ "$(${CURL} -fsS "${API}/System/Info/Public")" == *'"StartupWizardCompleted":true'* ]]
}

authenticate() {
  post_json "${API}/Users/AuthenticateByName" \
    "{\"Username\":\"$(json_escape "${2-${JELLYFIN_ADMIN_USERNAME}}")\",\"Pw\":\"$(json_escape "${1-${JELLYFIN_ADMIN_PASSWORD}}")\"}" \
    -H "${CLIENT_HDR}"
}

token_of() { sed -n 's/.*"AccessToken":"\([^"]*\)".*/\1/p'; }
user_id_of() { sed -n 's/.*"User":{[^}]*"Id":"\([^"]*\)".*/\1/p'; }

get_token() {
  authenticate | token_of
}

# Param: $1 name of the account; sets RESET_PIN and RESET_USER_ID and stages the session
# Returns: 2 when Jellyfin wrote no pin, which is its answer for a name it does not know
redeem_reset_pin() {
  local answer auth pin_file pin_token
  answer="$(${CURL} -fsS -X POST "${API}/Users/ForgotPassword" -H "Content-Type: application/json" -H "${CLIENT_HDR}" \
    -d "{\"EnteredUsername\":\"$(json_escape "$1")\"}")" || {
    log "ERROR: Jellyfin refused the password reset request"
    return 1
  }
  pin_file="$(printf '%s' "${answer}" | sed -n 's/.*"PinFile":"\([^"]*\)".*/\1/p')"
  RESET_PIN="$(container exec "${CT}" cat "${pin_file}" 2>/dev/null | sed -n 's/.*"Pin":"\([^"]*\)".*/\1/p')" || RESET_PIN=""
  if [ -z "${RESET_PIN}" ]; then
    log "Jellyfin accepted the reset request for '$1' but wrote no pin file"
    return 2
  fi
  post_json "${API}/Users/ForgotPassword/Pin" "{\"Pin\":\"$(json_escape "${RESET_PIN}")\"}" -H "${CLIENT_HDR}" >/dev/null || {
    log "ERROR: Jellyfin rejected the reset pin"
    return 1
  }
  auth="$(authenticate "${RESET_PIN}" "$1")" || auth=""
  pin_token="$(printf '%s' "${auth}" | token_of)"
  RESET_USER_ID="$(printf '%s' "${auth}" | user_id_of)"
  if [ -z "${pin_token}" ] || [ -z "${RESET_USER_ID}" ]; then
    log "ERROR: redeeming the reset pin cleared the stored password and '$1' still does not authenticate; the account is now WITHOUT a password"
    return 1
  fi
  use_token "${pin_token}" || {
    log "ERROR: could not stage the reset session token inside the container; '$1' is now WITHOUT a password"
    return 1
  }
}

# Param: $1 the new password of the account redeem_reset_pin signed in
replace_reset_password() {
  post_json "${API}/Users/${RESET_USER_ID}/Password" \
    "{\"CurrentPw\":\"$(json_escape "${RESET_PIN}")\",\"NewPw\":\"$(json_escape "$1")\"}" \
    -H "@${AUTH_HEADER_FILE}" >/dev/null || {
    log "ERROR: the password change was rejected; the reset already cleared the old one, so the account is now WITHOUT a password"
    return 1
  }
}

close_reset_session() {
  ${CURL} -fsS -X POST "${API}/Sessions/Logout" -H "@${AUTH_HEADER_FILE}" >/dev/null \
    || log "WARN: Jellyfin did not close the session of the reset pin"
}

realign_admin_password() {
  redeem_reset_pin "${JELLYFIN_ADMIN_USERNAME}" || return
  replace_reset_password "${JELLYFIN_ADMIN_PASSWORD}" || return
  close_reset_session
  log "realigned the administrator password with the one this deployment declares"
}

adopt_former_admin() {
  local account id policy random
  random="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
  if [ "${#random}" -ne 64 ]; then
    log "ERROR: this host gave no random password for '${JELLYFIN_FORMER_ADMIN_USERNAME}'; that account is unchanged"
    return 1
  fi
  redeem_reset_pin "${JELLYFIN_FORMER_ADMIN_USERNAME}" || return
  replace_reset_password "${random}" || return
  account="$(post_json "${API}/Users/New" \
    "{\"Name\":\"$(json_escape "${JELLYFIN_ADMIN_USERNAME}")\",\"Password\":\"$(json_escape "${JELLYFIN_ADMIN_PASSWORD}")\"}" \
    -H "@${AUTH_HEADER_FILE}")" || {
    log "ERROR: '${JELLYFIN_FORMER_ADMIN_USERNAME}' may not create the administrator this deployment declares; its own password was replaced, so give it a new one if a person uses it"
    return 1
  }
  id="$(printf '%s' "${account}" | sed -n 's/^{[^{]*"Id":"\([^"]*\)".*/\1/p')"
  policy="$(printf '%s' "${account}" | sed -n -e 's/"IsAdministrator":false/"IsAdministrator":true/' -e 's/.*"Policy":\({[^}]*}\).*/\1/p')"
  if [ -z "${id}" ]; then
    log "ERROR: Jellyfin answered the new administrator without its id"
    return 1
  fi
  if [[ "${policy}" != *'"IsAdministrator":true'* ]] \
    || ! post_json "${API}/Users/${id}/Policy" "${policy}" -H "@${AUTH_HEADER_FILE}" >/dev/null; then
    log "ERROR: Jellyfin did not make the new account an administrator"
    ${CURL} -fsS -X DELETE "${API}/Users/${id}" -H "@${AUTH_HEADER_FILE}" >/dev/null \
      || log "ERROR: '${JELLYFIN_ADMIN_USERNAME}' stays behind without the administrator right; delete it before the next deploy"
    return 1
  fi
  close_reset_session
  log "created the declared administrator and closed the local password of '${JELLYFIN_FORMER_ADMIN_USERNAME}'"
}

use_admin_token() {
  use_token "${TOKEN}" || return 1
  ${CURL} -fsS -o /dev/null "${API}/Auth/Keys" -H "@${AUTH_HEADER_FILE}" || {
    log "ERROR: '${JELLYFIN_ADMIN_USERNAME}' signs in but is no administrator; delete that account and deploy again"
    return 1
  }
}

seed_admin_and_get_token() {
  local realigned=0
  for _ in $(seq 1 40); do
    if complete_wizard; then log "completed the setup wizard"; fi
    TOKEN="$(get_token || true)"
    if [ -n "${TOKEN:-}" ] && wizard_completed; then
      use_admin_token
      return
    fi
    sleep 3
  done
  if [ -n "${TOKEN:-}" ]; then
    log "ERROR: the administrator authenticates but the setup wizard is still open"
    return 1
  fi
  realign_admin_password || realigned=$?
  [ "${realigned}" -ne 2 ] || { adopt_former_admin && realigned=0; }
  [ "${realigned}" -eq 0 ] || return 1
  TOKEN="$(get_token)" || TOKEN=""
  [ -n "${TOKEN:-}" ] || return 1
  wizard_completed || return 1
  use_admin_token
}

install_plugin() {
  if ${CURL} -fsS -X POST "${API}/Packages/Installed/${1}" -H "@${AUTH_HEADER_FILE}" >/dev/null 2>&1; then
    log "requested install: ${1}"
  else
    log "install request failed (already present?): ${1}"
  fi
}

install_ldap_plugin() {
  : "${JELLYFIN_LDAP_PLUGIN_URL:?missing (set via meta/addons/ldap-authentication.yml)}"
  : "${JELLYFIN_LDAP_PLUGIN_VERSION:?missing (set via meta/addons/ldap-authentication.yml)}"
  local tmp
  tmp="$(mktemp -d)"
  if ! ${HOST_CURL} --max-time 300 --retry 3 --retry-all-errors --retry-delay 2 -fsSL -o "${tmp}/ldap.zip" "${JELLYFIN_LDAP_PLUGIN_URL}"; then
    log "ERROR: failed to download LDAP plugin from ${JELLYFIN_LDAP_PLUGIN_URL}"
    rm -rf "${tmp}"; return 1
  fi
  if command -v md5sum >/dev/null 2>&1 \
     && ! echo "${JELLYFIN_LDAP_PLUGIN_MD5}  ${tmp}/ldap.zip" | md5sum -c - >/dev/null 2>&1; then
    log "ERROR: LDAP plugin checksum mismatch"; rm -rf "${tmp}"; return 1
  fi
  python3 -m zipfile -e "${tmp}/ldap.zip" "${tmp}/ldap"
  container exec "${CT}" mkdir -p "/config/plugins/LDAP Authentication_${JELLYFIN_LDAP_PLUGIN_VERSION}"
  # nocheck: container-cp - plugin payload is staged in a script-local tmp dir on the same node
  container cp "${tmp}/ldap/." "${CT}:/config/plugins/LDAP Authentication_${JELLYFIN_LDAP_PLUGIN_VERSION}"
  rm -rf "${tmp}"
  log "installed LDAP plugin ${JELLYFIN_LDAP_PLUGIN_VERSION} from GitHub release"
}

write_config() {
  container exec -i "${CT}" sh -c "mkdir -p /config/plugins/configurations && cat > /config/plugins/configurations/$1"
}

escape_for_xml() {
  local name value
  for name in "$@"; do
    value="$(printf '%s' "${!name}" \
      | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')"
    printf -v "${name}" '%s' "${value}"
  done
}

write_ldap_config() {
  escape_for_xml JELLYFIN_LDAP_SERVER JELLYFIN_LDAP_PORT JELLYFIN_LDAP_BIND_DN JELLYFIN_LDAP_BIND_PASSWORD \
    JELLYFIN_LDAP_BASE_DN JELLYFIN_LDAP_SEARCH_FILTER JELLYFIN_LDAP_SEARCH_ATTRIBUTES JELLYFIN_LDAP_ADMIN_FILTER \
    JELLYFIN_LDAP_UID_ATTR JELLYFIN_LDAP_PASSWORD_ATTR JELLYFIN_LDAP_PHOTO_ATTR
  write_config "LDAP-Auth.xml" <<XML
<?xml version="1.0" encoding="utf-8"?>
<PluginConfiguration xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <LdapServer>${JELLYFIN_LDAP_SERVER}</LdapServer>
  <LdapPort>${JELLYFIN_LDAP_PORT}</LdapPort>
  <UseSsl>false</UseSsl>
  <UseStartTls>false</UseStartTls>
  <SkipSslVerify>false</SkipSslVerify>
  <LdapBindUser>${JELLYFIN_LDAP_BIND_DN}</LdapBindUser>
  <LdapBindPassword>${JELLYFIN_LDAP_BIND_PASSWORD}</LdapBindPassword>
  <LdapBaseDn>${JELLYFIN_LDAP_BASE_DN}</LdapBaseDn>
  <LdapSearchFilter>${JELLYFIN_LDAP_SEARCH_FILTER}</LdapSearchFilter>
  <LdapSearchAttributes>${JELLYFIN_LDAP_SEARCH_ATTRIBUTES}</LdapSearchAttributes>
  <LdapAdminFilter>${JELLYFIN_LDAP_ADMIN_FILTER}</LdapAdminFilter>
  <EnableLdapAdminFilterMemberUid>false</EnableLdapAdminFilterMemberUid>
  <CreateUsersFromLdap>true</CreateUsersFromLdap>
  <AllowPassChange>false</AllowPassChange>
  <LdapUidAttribute>${JELLYFIN_LDAP_UID_ATTR}</LdapUidAttribute>
  <LdapUsernameAttribute>${JELLYFIN_LDAP_UID_ATTR}</LdapUsernameAttribute>
  <LdapPasswordAttribute>${JELLYFIN_LDAP_PASSWORD_ATTR}</LdapPasswordAttribute>
  <EnableLdapProfileImageSync>true</EnableLdapProfileImageSync>
  <LdapProfileImageAttribute>${JELLYFIN_LDAP_PHOTO_ATTR}</LdapProfileImageAttribute>
  <EnableAllFolders>true</EnableAllFolders>
</PluginConfiguration>
XML
  container exec -i "${CT}" sh -c "python3 -c \"import xml.dom.minidom,sys; xml.dom.minidom.parse('/config/plugins/configurations/LDAP-Auth.xml')\"" 2>/dev/null \
    || log "WARN: LDAP-Auth.xml not parseable by python (still written); confirm on live deploy"
}

sso_setup_failed() {
  if [ "${JELLYFIN_SSO_ENABLED}" != "true" ] || [ "${JELLYFIN_LDAP_PLUGIN_ENABLED}" = "true" ]; then
    log "WARN: $1"
    return 0
  fi
  log "ERROR: $1; the directory password is switched off, so without SSO only the local administrator can sign in"
  exit 1
}

sso_config() {
  cat <<JSON
{
  "SamlConfigs": {},
  "OidConfigs": {
    "Keycloak": {
      "OidEndpoint": "$(json_escape "${JELLYFIN_OIDC_ISSUER}")",
      "OidClientId": "$(json_escape "${JELLYFIN_OIDC_CLIENT_ID}")",
      "OidSecret": "$(json_escape "${JELLYFIN_OIDC_CLIENT_SECRET}")",
      "Enabled": true,
      "EnableAuthorization": true,
      "EnableAllFolders": true,
      "EnabledFolders": [],
      "Roles": [],
      "AdminRoles": ["$(json_escape "${JELLYFIN_OIDC_ADMIN_ROLE}")"],
      "EnableFolderRoles": false,
      "EnableLiveTv": false,
      "EnableLiveTvManagement": false,
      "LiveTvRoles": [],
      "LiveTvManagementRoles": [],
      "FolderRoleMapping": [],
      "RoleClaim": "$(json_escape "${JELLYFIN_OIDC_ROLE_CLAIM}")",
      "OidScopes": ["openid", "profile", "email"],
      "DefaultUsernameClaim": "$(json_escape "${JELLYFIN_OIDC_USERNAME_CLAIM}")",
      "DisablePushedAuthorization": true,
      "DisableHttps": ${JELLYFIN_OIDC_DISABLE_HTTPS}
    }
  }
}
JSON
}

[ "${JELLYFIN_LDAP_PLUGIN_ENABLED}" != "true" ] || write_ldap_config

if [ "${PHASE}" = "directory" ]; then
  # shellcheck disable=SC2016
  container exec "${CT}" sh -ec '
    set -- "/config/plugins/LDAP Authentication_"*
    [ ! -e "$1" ] || echo restart'
  exit 0
fi

if [ "${PHASE}" = "install" ]; then

wait_up
seed_admin_and_get_token || {
  log "ERROR: the administrator cannot authenticate after wizard retries; the deployed password does not match the running server"
  exit 1
}

if [ "${JELLYFIN_SSO_ENABLED}" = "true" ]; then
  post_json "${API}/Repositories" \
    "[{\"Name\":\"jellyfin-plugin-sso\",\"Url\":\"$(json_escape "${JELLYFIN_SSO_PLUGIN_MANIFEST}")\",\"Enabled\":true}]" \
    -H "@${AUTH_HEADER_FILE}" >/dev/null || log "WARN: Jellyfin did not take the repository of the SSO plugin"
fi

[ "${JELLYFIN_LDAP_PLUGIN_ENABLED}" = "true" ] && install_ldap_plugin
[ -n "${TOKEN:-}" ] && [ "${JELLYFIN_SSO_ENABLED}" = "true" ] && install_plugin "SSO%20Authentication"

sleep 10
log "plugin install phase complete (restart is driven by the calling task)"
exit 0

fi

if [ "${PHASE}" != "configure" ]; then
  log "ERROR: unknown JELLYFIN_PHASE '${PHASE}' (expected directory|install|configure)"
  exit 1
fi

wait_up
seed_admin_and_get_token || {
  log "ERROR: the administrator cannot authenticate after wizard retries; the deployed password does not match the running server"
  exit 1
}

if [ "${JELLYFIN_SSO_ENABLED}" = "true" ]; then
  SSO_PLUGIN_GUID="505ce9d1-d916-42fa-86ca-673ef241d7df"
  if post_json "${API}/Plugins/${SSO_PLUGIN_GUID}/Configuration" "$(sso_config)" -H "@${AUTH_HEADER_FILE}" >/dev/null; then
    log "configured SSO OIDC provider (Keycloak)"
  else
    sso_setup_failed "Jellyfin did not take the SSO provider; the SSO plugin may be missing"
  fi
fi

LOGIN_DISCLAIMER=""
LOGIN_CSS=""
if [ "${JELLYFIN_SSO_ENABLED}" = "true" ] && [ "${JELLYFIN_LOGIN_SSO_ENABLED}" = "true" ]; then
  LOGIN_DISCLAIMER='<form action="/sso/OID/start/Keycloak"><button class="raised block emby-button button-submit">Sign in with Keycloak</button></form>'
  LOGIN_CSS='a.raised.emby-button { padding: 0.9em 1em; color: inherit !important; } .disclaimerContainer { display: block; }'
fi
if [ "${JELLYFIN_LOGIN_FORM_ENABLED}" != "true" ]; then
  LOGIN_CSS="${LOGIN_CSS} #loginPage .manualLoginForm, #loginPage .visualLoginForm, #loginPage .btnManual, #loginPage .btnQuick, #loginPage .btnForgotPassword { display: none !important; }"
fi

if [ "${JELLYFIN_SSO_ENABLED}" = "true" ] || [ "${JELLYFIN_LOGIN_FORM_ENABLED}" != "true" ]; then
  if post_json "${API}/System/Configuration/branding" \
      "{\"LoginDisclaimer\":\"$(json_escape "${LOGIN_DISCLAIMER}")\",\"CustomCss\":\"$(json_escape "${LOGIN_CSS}")\",\"SplashscreenEnabled\":false}" \
      -H "@${AUTH_HEADER_FILE}" >/dev/null; then
    log "configured the login methods of the sign-in page via branding"
  else
    sso_setup_failed "Jellyfin did not take the sign-in page"
  fi
fi

log "auth provisioning complete (final restart is driven by the calling task)"
