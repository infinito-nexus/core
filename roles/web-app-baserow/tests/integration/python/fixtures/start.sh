#!/bin/sh
set -eu
echo "$$" >supervisord.pid
kill -0 "$(cat supervisord.pid)"
echo "${BASEROW_CADDY_USER}"
