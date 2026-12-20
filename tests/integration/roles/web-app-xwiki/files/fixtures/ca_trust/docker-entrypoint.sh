#!/bin/sh
printf 'argv=%s\n' "$*"
cat "$JAVA_HOME/lib/security/cacerts"
