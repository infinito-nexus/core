#!/bin/sh
set -eu
: > "$BUILDROOT/etc/machine-id"
rm -f "$BUILDROOT"/etc/ssh/ssh_host_*
mkdir -p "$BUILDROOT${INFINITO_VM_VERSION_FILE%/*}"
printf '%s\n' "$INFINITO_VM_TEMPLATE_VERSION" > "$BUILDROOT$INFINITO_VM_VERSION_FILE"
