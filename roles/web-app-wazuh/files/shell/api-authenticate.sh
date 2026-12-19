#!/usr/bin/env bash
# Param: $1 - base URL of the manager API.
# Param: $2.. - curl base command the request runs with.
# Environment:
#   API_USERNAME, API_PASSWORD  the manager container's API user, sent as the basic-auth user.
# Output:
#   the raw JWT of the authenticated API user.
# Exception: -k, wazuh-apid serves a self-signed cert it generates itself and the call targets the container's own loopback.
set -euo pipefail

: "${API_USERNAME:?API_USERNAME must be set in the manager container environment}"
: "${API_PASSWORD:?API_PASSWORD must be set in the manager container environment}"

url="$1"
shift
user="${API_USERNAME}:${API_PASSWORD}"
user="${user//\\/\\\\}"
"$@" -k -K <(printf 'user = "%s"\n' "${user//\"/\\\"}") -X POST "${url}/security/user/authenticate?raw=true"
