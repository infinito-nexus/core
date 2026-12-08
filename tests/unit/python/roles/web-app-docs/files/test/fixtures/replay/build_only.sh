#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source <(sed -n "/^build_replay_image() {/,/^}/p" "$1")
build_replay_image probe/debian:replay
