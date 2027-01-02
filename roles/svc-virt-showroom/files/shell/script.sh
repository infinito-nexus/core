#!/bin/bash
set -euo pipefail

bridge="$1"
shift

allow() {
  local tool="$1"
  shift
  if ! "${tool}" -C DOCKER-USER "$@" 2>/dev/null; then
    "${tool}" -I DOCKER-USER "$@"
  fi
}

for tool in iptables "$@"; do
  if ! "${tool}" -n -L DOCKER-USER >/dev/null 2>&1; then
    continue
  fi
  allow "${tool}" -o "${bridge}" -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT
  allow "${tool}" -i "${bridge}" -j ACCEPT
done
