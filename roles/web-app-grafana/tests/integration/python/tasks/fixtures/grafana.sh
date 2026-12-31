#!/bin/sh
set -eu
[ "$*" = "cli admin reset-admin-password --password-from-stdin" ]
cat >"$(dirname "$0")/password"
