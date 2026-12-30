#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
if [ -n "$STUB_IMAGE" ]; then
  app="$STUB_IMAGE/var/www/html"
  case "$*" in
    *bin/console*) touch "$STUB_IMAGE/tmp/console" "$app/var/console" || exit 255 ;;
  esac
  case "$*" in
    *assets:install*) mkdir -p "$app/public/bundles/administration/static" || exit 1 ;;
    *theme:compile*) touch "$app/public/theme/all.css" || exit 1 ;;
  esac
fi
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
