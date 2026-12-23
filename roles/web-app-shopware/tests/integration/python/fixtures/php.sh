#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
case "$*" in
  *random_bytes*) printf '%s\n' "$STUB_LOCK" ;;
  *information_schema*) [ "$STUB_DB_TABLES" = 0 ] || exit 100 ;;
  *InstalledVersions*|*system:config:get*) printf '6.7.13.0\n' ;;
  *user:change-password*) cat > "$STUB_LOG/lock" ;;
  -r*|*bin/console*) ;;
  *)
    printenv ADMIN_PASSWORD > "$STUB_LOG/password"
    cat > "$STUB_LOG/stdin"
    ;;
esac
