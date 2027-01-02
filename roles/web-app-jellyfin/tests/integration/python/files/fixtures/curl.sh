#!/usr/bin/env bash
record() {
  local file="$1" IFS=$'\x1f'
  shift
  printf '%s\x1e' "$*" >> "${STUB_LOG}/${file}"
}
record argv curl "$@"
url=""
body=""
output=""
prev=""
files=()
for arg in "$@"; do
  case "${arg}" in
    http://*) url="${arg}" ;;
    @-) body="$(cat)" ;;
  esac
  if [ "${prev}" = "-H" ] && [ "${arg:0:1}" = "@" ]; then
    files+=("${arg:1}")
  fi
  if [ "${prev}" = "-o" ]; then
    output="${arg}"
  fi
  prev="${arg}"
done
for file in "${files[@]}"; do
  record headers "${url}" "${file}" "$(cat "${file}")"
done
[ "${url}" != "${STUB_REFUSED_URL}" ] || exit 22
case "${url}" in
  */System/Info/Public)
    completed=false
    [ ! -e "${STUB_LOG}/wizard-closed" ] || completed=true
    printf '{"ServerName":"jellyfin","StartupWizardCompleted":%s}' "${completed}"
    ;;
  */Startup/*)
    [ ! -e "${STUB_LOG}/wizard-closed" ] || exit 22
    case "${url}:${body}" in
      */Startup/User:?*)
        ! rm "${STUB_LOG}/starting" 2>/dev/null || exit 22
        : > "${STUB_LOG}/password-accepted"
        ;;
      */Startup/RemoteAccess:*)
        [ ! -e "${STUB_LOG}/remote-access-broken" ] || exit 22
        ! rm "${STUB_LOG}/remote-access-fails-once" 2>/dev/null || exit 22
        ;;
      */Startup/Complete:*) : > "${STUB_LOG}/wizard-closed" ;;
    esac
    ;;
  */Users/AuthenticateByName)
    case "${body}" in
      *"\"Pw\":\"${STUB_PIN}\""*) printf '%s' "${STUB_PIN_AUTH_RESPONSE}" ;;
      *) [ ! -e "${STUB_LOG}/password-accepted" ] || printf '%s' "${STUB_AUTH_RESPONSE}" ;;
    esac
    ;;
  */Users/ForgotPassword)
    printf '{"Action":"PinCode","PinFile":"/config/passwordreset-own.json"}'
    printf '{"Pin":"of-somebody-else"}' > "${STUB_CONFIG}/passwordreset-a.json"
    [ ! -e "${STUB_LOG}/admin-unknown" ] || [[ "${*}" == *"\"EnteredUsername\":\"${JELLYFIN_FORMER_ADMIN_USERNAME}\""* ]] || exit 0
    printf '{"Pin":"%s"}' "${STUB_PIN}" > "${STUB_CONFIG}/passwordreset-own.json"
    ;;
  */ldap-plugin.zip) cp "${STUB_PLUGIN}" "${output}" ;;
  */Users/*/Password) [ -e "${STUB_LOG}/admin-unknown" ] || : > "${STUB_LOG}/password-accepted" ;;
  */Users/New)
    [ -e "${STUB_LOG}/admin-unknown" ] || exit 22
    : > "${STUB_LOG}/password-accepted"
    printf '%s' "${STUB_NEW_ACCOUNT}"
    ;;
esac
