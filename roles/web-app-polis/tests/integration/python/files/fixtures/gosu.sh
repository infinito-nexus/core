#!/usr/bin/env bash
echo "as $1"
export FIXTURE_UID=70
exec "${@:2}"
