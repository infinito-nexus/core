#!/usr/bin/env bash
# Param: $1 output file (pacman's %o), $2 URL (pacman's %u), $3 optional "next-mirror": give up on a mirror that is silent for 10 seconds and try a file once, because pacman takes the next mirror itself; only a signature is still retried, because pacman asks no other mirror for it. Exits 0 only on a complete download, else with curl's exit code.
set -euo pipefail

output="$1"
url="$2"
host="${url#*://}"
host="${host%%/*}"
offset=0
if [[ -f "${output}" ]]; then
	offset="$(stat -c %s -- "${output}")"
fi
tries=4
stall_limit=()
if [[ "${3:-}" == next-mirror ]]; then
	stall_limit=(--speed-limit 1 --speed-time 10)
	[[ "${url}" == *.sig ]] || tries=1
elif [[ -n "${3:-}" ]]; then
	echo "Unknown third argument '$3', expected next-mirror" >&2
	exit 2
fi

for ((try = 1; try <= tries; try++)); do
	# nocheck: curl-timeout  pacman package downloads are size-unbounded; a --max-time would truncate large transfers
	reply="$(curl -L -C - -f --connect-timeout 5 "${stall_limit[@]}" -w '%{http_code} %header{retry-after}' -o "${output}" "${url}")" && exit 0
	status=$?
	code="${reply%% *}"
	retry_after="${reply#* }"
	echo "Try ${try}/${tries} of ${url##*/} from ${host##*@} failed: curl exit ${status}, HTTP ${code}" >&2
	if [[ "${code}" == 404 || "${code}" == 410 ]] || ((try == tries)); then
		exit "${status}"
	fi
	if [[ -f "${output}" ]]; then
		truncate -s "${offset}" -- "${output}"
	fi
	delay=2
	if [[ "${code}" == 429 || "${code}" == 503 ]] && [[ "${retry_after}" =~ ^[0-9]{1,9}$ ]]; then
		delay=$((10#${retry_after} < 2 ? 2 : (10#${retry_after} > 30 ? 30 : 10#${retry_after})))
	fi
	sleep "${delay}"
done
