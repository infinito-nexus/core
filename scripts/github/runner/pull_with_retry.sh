#!/usr/bin/env bash
# Param: $1  image to pull, every failed pull is tried again; or --login to sign in to ghcr.io, where only a transport fault is tried again
# Param: GHCR_USER, GHCR_TOKEN  credentials for --login
set -euo pipefail

max_attempts="${MAX_ATTEMPTS:-7}"
retry_delay_seconds="${RETRY_DELAY_SECONDS:-20}"
attempt=1
reason=""

refusal='denied|[Uu]nauthorized'
transport_fault='[Tt]imeout|timed out|deadline exceeded|connection (refused|reset|lost)|closed (network|idle) connection|GOAWAY|stream error|broken pipe|unreachable|no route to host|no such host|server misbehaving|in name resolution|EOF|(status:|HTTP|status from [A-Z]+ request to [^ ]+) 5[0-9]{2}'

sign_in() {
	if reason="$(printf '%s' "${GHCR_TOKEN}" | docker login ghcr.io --username "${GHCR_USER}" --password-stdin 2>&1)"; then
		printf '%s\n' "${reason}"
		return
	fi
	if [[ "${reason}" =~ ${refusal} || ! "${reason}" =~ ${transport_fault} ]]; then
		echo "docker ${label} was refused or met no transport fault on attempt ${attempt}/${max_attempts}, so it is not tried again: ${reason}" >&2
		exit 1
	fi
	return 1
}

if [[ "${1:?Usage: pull_with_retry.sh <image> | --login}" == --login ]]; then
	: "${GHCR_USER:?}" "${GHCR_TOKEN:?}"
	label="login ghcr.io"
	action=(sign_in)
else
	label="pull $1"
	action=(docker pull "$1")
fi

while true; do
	echo "=== docker ${label} attempt ${attempt}/${max_attempts} ==="
	if "${action[@]}"; then
		echo "docker ${label} worked on attempt ${attempt}/${max_attempts}."
		break
	fi

	if [[ "${attempt}" -ge "${max_attempts}" ]]; then
		echo "docker ${label} failed after ${max_attempts} attempts${reason:+: ${reason}}." >&2
		exit 1
	fi

	echo "Attempt ${attempt}/${max_attempts} failed${reason:+: ${reason}}. Retrying in ${retry_delay_seconds}s..."
	sleep "${retry_delay_seconds}"
	attempt=$((attempt + 1))
done
