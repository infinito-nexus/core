#!/bin/sh
# Param FAKE_ROOT: root folder of the guest.
set -eu
id="${FAKE_ROOT:?}/etc/machine-id"
[ -s "$id" ] || echo fedcba9876543210fedcba9876543210 >"$id"
