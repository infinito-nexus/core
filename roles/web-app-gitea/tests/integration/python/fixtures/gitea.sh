#!/bin/sh
printf '%s\n' "$@" >"$RECORD_DIR/argv"
printf '%s\n' "$GITEA_LDAP_BIND_PASSWORD" >"$RECORD_DIR/ldap_env"
printf '%s\n' "$GITEA_OIDC_CLIENT_SECRET" >"$RECORD_DIR/oidc_env"
