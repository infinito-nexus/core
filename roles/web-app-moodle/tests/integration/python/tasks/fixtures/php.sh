#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
printenv "$STUB_SECRET_ENV" > "$STUB_LOG/password"
cat > "$STUB_LOG/stdin"
