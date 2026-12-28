#!/bin/sh
set -eu
printf '%s\n' "$BASEROW_SSO_DIRECTORY_USERS" >>"$(dirname "$0")/directories.jsonl"
number="$(wc -l <"$(dirname "$0")/directories.jsonl" | tr -d ' ')"
printf 'skipped administrator: the account has no matching Keycloak email\n'
printf 'skipped person-of-call-%s: the Keycloak email is not verified\n' "$number"
printf 'BIND_STATE=unchanged\n'
exit "$(cat "$STUB_ROOT/exit")"
