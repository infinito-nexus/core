#!/bin/sh
set -eu
: > "$BUILDROOT/etc/machine-id"
rm -f "$BUILDROOT"/etc/ssh/ssh_host_*
mkdir -p "$BUILDROOT${VM_VERSION_FILE%/*}"
printf '%s\n' "$VM_TEMPLATE_VERSION" > "$BUILDROOT$VM_VERSION_FILE"
