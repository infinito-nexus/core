#!/bin/sh
set -eu
: >"$IMAGE/home/git/puma.pid"
exec "${0%/*}/rails.sh"
