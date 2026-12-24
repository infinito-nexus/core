#!/usr/bin/env bash
record() {
  local file="$1" IFS=$'\x1f'
  shift
  printf '%s\x1e' "$*" >> "${STUB_LOG}/${file}"
}
record argv curl "$@"
url=""
body=""
prev=""
output=""
files=()
for arg in "$@"; do
  case "${arg}" in
    http://*) url="${arg}" ;;
    @-) body="$(cat)" ;;
  esac
  if [ "${prev}" = "-H" ] && [ "${arg:0:1}" = "@" ]; then
    files+=("${arg:1}")
  fi
  [ "${prev}" != "-o" ] || output="${arg}"
  prev="${arg}"
done
for file in "${files[@]}"; do
  record headers "${url}" "${file}" "$(cat "${file}")"
done
case "${url}" in
  */Users/AuthenticateByName)
    case "${body}" in
      *"\"Pw\":\"${STUB_PIN}\""*) printf '%s' "${STUB_PIN_AUTH_RESPONSE}" ;;
      *) [ ! -e "${STUB_LOG}/password-accepted" ] || printf '%s' "${STUB_AUTH_RESPONSE}" ;;
    esac
    ;;
  */Users/ForgotPassword)
    printf '{"Pin":"%s"}' "${STUB_PIN}" > "${STUB_CONFIG}/passwordreset.json"
    ;;
  */Users/*/Password) : > "${STUB_LOG}/password-accepted" ;;
  */ldap.zip) cp "${STUB_LDAP_ZIP}" "${output}" ;;
esac
