#!/usr/bin/env bash
# Param: $1 list of the certificates to hold, one per line: file name|profile|common name|alternative names
# Param: $2 directory that holds the authority, the certificates and their keys
# Param: $3 days an issued certificate is valid
# Param: $4 days a certificate may have left before it is replaced
# Param: $5 days the authority is valid
# Param: WAZUH_SERVICE_GID group the Wazuh services read their certificates through
# Returns: one line "ISSUED <file name>" per replaced certificate, and "PENDING" while the file restart-pending exists
set -euo pipefail

: "${WAZUH_SERVICE_GID:?WAZUH_SERVICE_GID must name the group the Wazuh services read their certificates through}"
list="${1:?the list of the certificates is missing}"
dir="${2:?the certificate directory is missing}"
valid_days="${3:?the validity of a certificate is missing}"
renewal_days="${4:?the renewal window is missing}"
authority_days="${5:?the validity of the authority is missing}"

pending=restart-pending
work="$(mktemp -d "${dir}/.issue.XXXXXX")"
trap 'rm -rf "${work}"' EXIT

lasts() {
  openssl x509 -in "$1" -noout -checkend "$(($2 * 86400))" >/dev/null 2>&1
}

belongs() {
  local certified held
  certified="$(openssl x509 -in "$1" -noout -pubkey 2>/dev/null)" || return 1
  held="$(openssl pkey -in "$2" -pubout 2>/dev/null)" || return 1
  [[ "${certified}" == "${held}" ]]
}

place() {
  chown "0:$2" "${work}/$1"
  chmod "$3" "${work}/$1"
  mv -f "${work}/$1" "${dir}/$1"
}

new_key() {
  if ! (umask 077 && openssl genpkey -algorithm RSA -pkeyopt "rsa_keygen_bits:$2" -out "${work}/$1" 2>"${work}/key.log"); then
    cat "${work}/key.log" >&2
    return 1
  fi
}

issue_authority() {
  : >"${dir}/${pending}"
  if ! belongs "${dir}/root-ca.pem" "${dir}/root-ca-key.pem"; then
    new_key root-ca-key.pem 4096
    place root-ca-key.pem 0 0600
  fi
  printf '%s\n' \
    '[req]' 'distinguished_name = dn' 'x509_extensions = authority' '[dn]' '[authority]' \
    'basicConstraints = critical, CA:TRUE' \
    'keyUsage = critical, keyCertSign, cRLSign' \
    'subjectKeyIdentifier = hash' >"${work}/authority.cnf"
  openssl req -x509 -new -sha256 -days "${authority_days}" -config "${work}/authority.cnf" \
    -key "${dir}/root-ca-key.pem" -set_serial "0x$(openssl rand -hex 16)" \
    -subj '/C=US/L=California/O=Wazuh/OU=Wazuh/CN=Wazuh Root CA' -out "${work}/root-ca.pem"
  place root-ca.pem "${WAZUH_SERVICE_GID}" 0640
  echo 'ISSUED root-ca'
}

issue_certificate() {
  local name="$1" profile="$2" common_name="$3" alternative_names="$4"
  local usage subject reader="${WAZUH_SERVICE_GID}" mode=0640
  local vendor_order="/C=US/L=California/O=Wazuh/OU=Wazuh/CN=${common_name}"
  local indexer_order="/CN=${common_name}/OU=Wazuh/O=Wazuh/L=California/C=US"
  case "${profile}" in
  listener | dashboard) usage='serverAuth' subject="${vendor_order}" ;;
  indexer) usage='serverAuth, clientAuth' subject="${indexer_order}" ;;
  admin) usage='clientAuth' subject="${indexer_order}" reader=0 mode=0600 ;;
  *)
    echo "ERROR: ${name} asks for the unknown profile '${profile}'" >&2
    return 1
    ;;
  esac
  {
    printf '%s\n' \
      'basicConstraints = critical, CA:FALSE' \
      'keyUsage = critical, digitalSignature, keyEncipherment' \
      'subjectKeyIdentifier = hash' \
      'authorityKeyIdentifier = keyid' \
      "extendedKeyUsage = ${usage}"
    [[ -z "${alternative_names}" ]] || printf 'subjectAltName = %s\n' "${alternative_names}"
  } >"${work}/leaf.cnf"
  : >"${dir}/${pending}"
  new_key "${name}-key.pem" 2048
  openssl req -new -sha256 -key "${work}/${name}-key.pem" -subj "${subject}" -out "${work}/leaf.csr"
  openssl x509 -req -sha256 -days "${valid_days}" -in "${work}/leaf.csr" \
    -CA "${dir}/root-ca.pem" -CAkey "${dir}/root-ca-key.pem" \
    -set_serial "0x$(openssl rand -hex 16)" -extfile "${work}/leaf.cnf" -out "${work}/${name}.pem"
  if [[ "${profile}" == listener ]]; then
    cat "${dir}/root-ca.pem" >>"${work}/${name}.pem"
  fi
  printf '%s\n' "${line}" >"${work}/${name}.spec"
  rm -f "${dir}/${name}.spec"
  place "${name}-key.pem" "${reader}" "${mode}"
  place "${name}.pem" "${reader}" "${mode}"
  place "${name}.spec" 0 0600
  echo "ISSUED ${name}"
}

if ! belongs "${dir}/root-ca.pem" "${dir}/root-ca-key.pem" || ! lasts "${dir}/root-ca.pem" "${valid_days}"; then
  issue_authority
fi

held=" root-ca.pem root-ca-key.pem ${pending} "
while IFS= read -r -u 3 line || [[ -n "${line}" ]]; do
  [[ -n "${line}" ]] || continue
  IFS='|' read -r name profile common_name alternative_names <<<"${line}"
  : "${name:?a line of ${list} names no file}" "${common_name:?${name} has no common name}"
  held+="${name}.pem ${name}-key.pem ${name}.spec "
  if [[ "$(cat "${dir}/${name}.spec" 2>/dev/null)" == "${line}" ]] &&
    belongs "${dir}/${name}.pem" "${dir}/${name}-key.pem" &&
    lasts "${dir}/${name}.pem" "${renewal_days}" &&
    openssl verify -CAfile "${dir}/root-ca.pem" "${dir}/${name}.pem" >/dev/null 2>&1; then
    continue
  fi
  issue_certificate "${name}" "${profile}" "${common_name}" "${alternative_names}"
done 3<"${list}"

shopt -s dotglob nullglob
for file in "${dir}"/*; do
  [[ ! -f "${file}" || "${held}" == *" ${file##*/} "* ]] || rm -f "${file}"
done
[[ ! -e "${dir}/${pending}" ]] || echo PENDING
