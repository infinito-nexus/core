#!/usr/bin/env bash
# shellcheck disable=SC2034
SCRIPT="test"
# shellcheck source=/dev/null
source "$1"
guard_workspace_inventory "$2"
