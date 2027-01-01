#!/bin/sh
set -eu
: >"$IMAGE/var/lib/grafana/grafana.db"
: >"$IMAGE/tmp/plugin3887771693"
echo "prometheus plugin registered"
