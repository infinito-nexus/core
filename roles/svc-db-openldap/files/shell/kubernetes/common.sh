# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-openldap/tests/integration/python/files/kubernetes/test_real_servers.py
# shellcheck shell=bash
# Param: INSTANCES      - space-separated addresses of all instances, in the order of their numbers
# Param: ORDINAL        - number of this instance, from 0
# Param: OWN_ADDRESS    - address of this pod, the only one the server listens on
# Param: CLUSTER        - name of the cluster, which the name of each instance starts with
# Param: GENERATION     - name of the directory the cluster holds, empty until there is one
# Param: DATA_FOLDER    - volume of the instance, with one folder per directory
# Param: RUN_FOLDER     - folder for the socket and the settings of the running server
# Param: SECRETS        - folder with the settings of each instance and the passwords
# Param: SUFFIX         - suffix of the directory
# Param: INSTANCE_PORT  - port the instances answer each other and the proxy on
# Param: ANSWER_SECONDS - seconds another instance has for an answer
export LC_ALL=C
shopt -u patsub_replacement

OWN="${DATA_FOLDER:?}/${GENERATION}"
SELF=""
HOSTS=()

say() {
  echo "[directory] $*" >&2
}

is_generation() {
  [[ "$1" =~ ^[0-9a-f]{16}$ ]]
}

for address in "${OWN_ADDRESS:?}" ${INSTANCES:?}; do
  if [[ ! "${address}" =~ ^[0-9a-fA-F.:]+$ ]]; then
    say "no address of an instance: ${address}"
    exit 1
  fi
  [[ "${address}" != *:* ]] || address="[${address}]"
  HOSTS+=("${address}")
done
# shellcheck disable=SC2034  # read by the programs that load this file
LISTEN="ldap://${HOSTS[0]}:${INSTANCE_PORT:?}/"
HOSTS=("${HOSTS[@]:1}")
# shellcheck disable=SC2034  # read by the programs that load this file
SELF="${HOSTS[${ORDINAL:?}]}"

# Arguments:
#   $1  the name of a directory
#   $2  a new folder for the settings of the server that opens it
write_settings() {
  local text hash number
  hash="$(slappasswd -n -h '{SSHA}' -T "${SECRETS:?}/root_password")"
  text="$(<"${SECRETS}/${CLUSTER:?}-${ORDINAL}.ldif")"
  text="${text//@GENERATION@/$1}"
  text="${text//@ROOT_PW_HASH@/${hash}}"
  text="${text//@REPLICA_PW@/$(<"${SECRETS}/replica_password")}"
  for number in "${!HOSTS[@]}"; do
    text="${text//\/\/${CLUSTER}-${number}:/\/\/${HOSTS[${number}]}:}"
  done
  mkdir -p "$2"
  (
    umask 077
    printf '%s\n' "${text}" >"$2.ldif"
  )
  slapadd -n 0 -F "$2" -l "$2.ldif"
  rm "$2.ldif"
}

# Arguments:
#   $@  how ldapsearch reaches an instance and signs in
# Output: how far the instance has copied, one line per instance that ever wrote.
#         Nothing before it holds the whole directory: a server writes this down
#         after the last entry of the first copy.
progress_of() {
  timeout "${ANSWER_SECONDS:?}" ldapsearch -LLL -o ldif-wrap=no "$@" \
    -s base -b "${SUFFIX:?}" contextCSN 2>/dev/null | sed -n 's/^contextCSN: //p'
}

own_progress() {
  progress_of -Q -Y EXTERNAL -H ldapi:///
}

# Arguments:
#   $1  the address of another instance
# Output: as progress_of. Only one with the same directory knows the login.
progress_at() {
  progress_of -x -H "ldap://$1:${INSTANCE_PORT}" \
    -D "cn=${GENERATION},cn=replication" -y "${SECRETS}/replica_password"
}

# Arguments:
#   $1  how far one instance has copied
#   $2  how far another one has to be
# Returns: whether the first one holds everything the second one has
covers() {
  local wanted sid held
  [[ -n "$2" ]] || return 1
  while read -r wanted; do
    sid="$(cut -d '#' -f 3 <<<"${wanted}")"
    held="$(grep "^[^#]*#[^#]*#${sid}#" <<<"$1")" || return 1
    [[ ! "${held}" < "${wanted}" ]] || return 1
  done <<<"$2"
}

# Arguments:
#   $1  an address of this instance
# Returns: whether its server answers there
answers() {
  timeout "${ANSWER_SECONDS}" ldapsearch -x -H "$1" -s base -b "" 1.1 >/dev/null 2>&1
}

forget_others() {
  local folder
  [[ -n "${GENERATION}" && -e "${OWN}/complete" ]] || return 0
  for folder in "${DATA_FOLDER}"/*/; do
    folder="${folder%/}"
    if is_generation "${folder##*/}" && [[ "${folder}" != "${OWN}" ]]; then
      rm -rf "${folder}"
    fi
  done
}
