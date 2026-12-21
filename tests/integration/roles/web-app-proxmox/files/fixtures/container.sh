#!/bin/sh
printf '%s\n' "$@" > "$OUT/argv"
printf '%s' "$PROXMOX_REALM_CLIENT_SECRET_B64" > "$OUT/env"
cat > "$OUT/stdin"
