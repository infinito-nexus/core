#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
printf '%s' "$MYSQL_PWD" > "$STUB_LOG/password"
cat > "$STUB_LOG/sql"
