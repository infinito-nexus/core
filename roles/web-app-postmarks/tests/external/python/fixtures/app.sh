#!/bin/sh
set -eu
mkdir -p /app/.data
chown 999:999 /app/.data
exec sleep 600
