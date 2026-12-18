#!/usr/bin/env bash
# shellcheck shell=bash
# Param: $1 root the device nodes lie below, / on the host
# Param: $2... device paths a deploy requires; every one a kernel module provides gets that module loaded

set -euo pipefail

DEV_ROOT="${1:?name the root the device nodes lie below, / on the host}"
shift

if (($# == 0)); then
	echo "::error::name at least one device path to load" >&2
	exit 1
fi

declare -A DEVICE_MODULES=(
	["/dev/vhost-vsock"]=vhost_vsock
)

load_device() {
	local device="$1" module output
	module="${DEVICE_MODULES[${device}]:-}"
	if [ -z "${module}" ]; then
		echo "${device}: no kernel module provides it, the deploy checks it"
		return 0
	fi
	if ! output="$(modprobe "${module}" 2>&1)"; then
		echo "::error::modprobe ${module} failed, so ${device} is missing: ${output}" >&2
		exit 1
	fi
	if [ ! -c "${DEV_ROOT%/}${device}" ]; then
		echo "::error::${device} is no character device after modprobe ${module}" >&2
		exit 1
	fi
	echo "${device}: ${module} loaded"
}

for device in "$@"; do
	load_device "${device}"
done
