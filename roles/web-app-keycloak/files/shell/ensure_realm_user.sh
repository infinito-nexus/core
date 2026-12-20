#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# Ensure a Keycloak realm user exists with the desired profile/password.
#
# Runs on the host and executes kcadm inside the Keycloak container.
#
# REQUIRED environment variables:
#   KEYCLOAK_EXEC_CONTAINER
#   KEYCLOAK_KCADM
#   KEYCLOAK_REALM
#   KEYCLOAK_USERNAME
#   KEYCLOAK_EMAIL          set on create; an existing unmarked user with another email aborts
#   KEYCLOAK_MANAGED_ATTRIBUTE  admin-only attribute marking accounts this script provisioned
#
# REQUIRED on stdin (first line):
#   the serialized Keycloak CredentialRepresentation
#
# OPTIONAL:
#   KEYCLOAK_FIRSTNAME
#   KEYCLOAK_LASTNAME
#   KEYCLOAK_USER_ENABLED   true|false (default: true)
#   KEYCLOAK_UIDNUMBER      posix uid, mirrored into the uidNumber attribute
###############################################################################

: "${KEYCLOAK_EXEC_CONTAINER:?missing KEYCLOAK_EXEC_CONTAINER}"
: "${KEYCLOAK_KCADM:?missing KEYCLOAK_KCADM}"
: "${KEYCLOAK_REALM:?missing KEYCLOAK_REALM}"
: "${KEYCLOAK_USERNAME:?missing KEYCLOAK_USERNAME}"
: "${KEYCLOAK_EMAIL:?missing KEYCLOAK_EMAIL}"
: "${KEYCLOAK_MANAGED_ATTRIBUTE:?missing KEYCLOAK_MANAGED_ATTRIBUTE}"
IFS= read -r KEYCLOAK_CREDENTIAL_JSON || : # nocheck: shell-or-true -- read returns 1 on a last line without a newline; the next line rejects an empty value
: "${KEYCLOAK_CREDENTIAL_JSON:?missing the credential on stdin}"

KEYCLOAK_FIRSTNAME="${KEYCLOAK_FIRSTNAME:-}"
KEYCLOAK_LASTNAME="${KEYCLOAK_LASTNAME:-}"
KEYCLOAK_USER_ENABLED="${KEYCLOAK_USER_ENABLED:-true}"
KEYCLOAK_UIDNUMBER="${KEYCLOAK_UIDNUMBER:-}"

# shellcheck disable=SC2016 # Inner $vars are intentionally expanded by the container shell, not the host.
printf '%s' "${KEYCLOAK_CREDENTIAL_JSON}" | ${KEYCLOAK_EXEC_CONTAINER} sh -lc '
  set -euo pipefail

  USERNAME="$1"
  REALM="$2"
  EMAIL="$3"
  FIRSTNAME="$4"
  LASTNAME="$5"
  ENABLED="$6"
  KCADM="$7"
  UIDNUMBER="$8"
  MANAGED="$9"
  CREDENTIAL="$(cat)"

  find_user() {
    $KCADM get users -r "$REALM" -q exact=true -q username="$USERNAME" "$@" --fields id,username,email,emailVerified --format csv --noquotes \
      | awk -F, -v u="$USERNAME" "!found && tolower(\$1) ~ /^[0-9a-f]+-[0-9a-f]+-[0-9a-f]+-[0-9a-f]+-[0-9a-f]+\$/ && tolower(\$2) == tolower(u) { print; found = 1 }"
  }

  ROW="$(find_user)"
  USER_ID="$(printf "%s" "$ROW" | cut -d, -f1)"

  CREATED=false
  ADOPTED=false
  MARKED_ID=""
  if [ -n "$USER_ID" ]; then
    MARKED_ID="$(find_user -q "q=$MANAGED:true" | cut -d, -f1)"
  fi
  if [ -n "$USER_ID" ] && [ "$MARKED_ID" != "$USER_ID" ]; then
    EXISTING_EMAIL="$(printf "%s" "$ROW" | cut -d, -f3)"
    if [ "$(printf "%s" "$EXISTING_EMAIL" | tr "[:upper:]" "[:lower:]")" != "$(printf "%s" "$EMAIL" | tr "[:upper:]" "[:lower:]")" ]; then
      echo "[keycloak][user] refusing to adopt existing account $USERNAME ($USER_ID) in realm $REALM: it lacks the $MANAGED marker and its email does not match the inventory email" >&2
      exit 1
    fi
    if [ "$(printf "%s" "$ROW" | cut -d, -f4)" != true ]; then
      REGISTRATION="$($KCADM get "realms/$REALM" --fields registrationAllowed --format csv --noquotes | tail -n 1)"
      if [ "$REGISTRATION" != false ]; then
        echo "[keycloak][user] refusing to adopt existing account $USERNAME ($USER_ID) in realm $REALM: its email is unverified and the realm allows self-registration; verify the account and set $MANAGED=true on it, or delete it" >&2
        exit 1
      fi
    fi
    ADOPTED=true
  fi
  if [ -z "${USER_ID:-}" ]; then
    $KCADM create users -r "$REALM" \
      -s "username=$USERNAME" \
      -s "enabled=$ENABLED" \
      -s "email=$EMAIL" \
      -s "firstName=$FIRSTNAME" \
      -s "lastName=$LASTNAME" \
      -s "attributes.$MANAGED=true"
    CREATED=true

    ROW="$(find_user)"
    USER_ID="$(printf "%s" "$ROW" | cut -d, -f1)"
  fi

  if [ -z "${USER_ID:-}" ]; then
    echo "[keycloak][user] failed to resolve user id for $USERNAME in realm $REALM" >&2
    exit 1
  fi

  if [ "$ADOPTED" = true ]; then
    $KCADM update "users/$USER_ID" -r "$REALM" -s "enabled=false"
    printf "%s" "$CREDENTIAL" \
      | $KCADM update "users/$USER_ID/reset-password" -r "$REALM" -n -f -
    FACTORS="$($KCADM get "users/$USER_ID/credentials" -r "$REALM" --fields id,type --format csv --noquotes \
      | awk -F, "\$2 != \"password\" && \$1 ~ /^[0-9a-f]+-[0-9a-f]+-[0-9a-f]+-[0-9a-f]+-[0-9a-f]+\$/ { print \$1 }")"
    for FACTOR in $FACTORS; do
      $KCADM delete "users/$USER_ID/credentials/$FACTOR" -r "$REALM"
    done
    PROVIDERS="$($KCADM get "users/$USER_ID/federated-identity" -r "$REALM" --fields identityProvider --format csv --noquotes | awk "!/^\[/")"
    for PROVIDER in $PROVIDERS; do
      $KCADM delete "users/$USER_ID/federated-identity/$PROVIDER" -r "$REALM"
    done
    $KCADM create "users/$USER_ID/logout" -r "$REALM"
    echo "[keycloak][user] adopted unmarked account $USERNAME ($USER_ID): password replaced, other credentials and linked identity providers removed, sessions ended"
  fi

  $KCADM update users/$USER_ID -r "$REALM" \
    -s "enabled=$ENABLED" \
    -s "firstName=$FIRSTNAME" \
    -s "lastName=$LASTNAME" \
    -s "attributes.$MANAGED=true"

  if [ -n "$UIDNUMBER" ]; then
    $KCADM update users/$USER_ID -r "$REALM" -s "attributes.uidNumber=$UIDNUMBER"
  fi

  if [ "$ADOPTED" != true ]; then
    printf "%s" "$CREDENTIAL" \
      | $KCADM update "users/$USER_ID/reset-password" -r "$REALM" -n -f -
  fi

  if [ "$CREATED" = true ]; then
    echo "[keycloak][user] created: $USERNAME ($USER_ID)"
  else
    echo "[keycloak][user] updated: $USERNAME ($USER_ID)"
  fi
' sh \
  "${KEYCLOAK_USERNAME}" \
  "${KEYCLOAK_REALM}" \
  "${KEYCLOAK_EMAIL}" \
  "${KEYCLOAK_FIRSTNAME}" \
  "${KEYCLOAK_LASTNAME}" \
  "${KEYCLOAK_USER_ENABLED}" \
  "${KEYCLOAK_KCADM}" \
  "${KEYCLOAK_UIDNUMBER}" \
  "${KEYCLOAK_MANAGED_ATTRIBUTE}"
