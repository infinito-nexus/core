#!/usr/bin/env bash
# Param $1: "order" prints the mirrors that follow, fastest first; "rank" puts the fastest first in the mirror lists that follow; "fetch" loads one pinned file from the fastest of its addresses; nothing points an Ubuntu image at the mirrors of the environment and ranks them before every apt update.
# Param $2...: the mirrors for "order", the files for "rank", the file and then its addresses for "fetch". Their order decides between mirrors that are equally fast.
# Param INFINITO_APT_UBUNTU_MIRRORS, INFINITO_APT_UBUNTU_PORTS_MIRRORS: without a mode, the mirrors of the image.
# Param FETCH_SUM: for "fetch", sha256:<sum> or sha512:<sum> of the file; anything else is refused and the next address asked.
# Param FETCH_MODE: for "fetch", the rights of the file.
# Param FETCH_SLOWEST, FETCH_PATIENCE: for "fetch", an address is left once it stays below this many bytes per second for this many seconds.
# Param FETCH_ROUNDS: for "fetch", how often every address is asked.
set -euo pipefail

bytes_per_second() {
	local code rate
	if ! read -r code rate < <(curl --silent --location --output /dev/null --max-time 5 --range 0-524287 \
		--write-out '%{http_code} %{speed_download}\n' "$1") || [[ "${code}" != 20[06] ]]; then
		rate=0
	fi
	echo "[mirrors] ${1}: ${rate%.*} bytes per second" >&2
	echo "${rate%.*}"
}

# Param $1: what is measured below each address, $2...: the addresses
fastest_first() {
	local address
	for address in "${@:2}"; do
		printf '%s %s\n' "$(bytes_per_second "${address%/}$1")" "${address}"
	done | sort --stable --key=1,1nr | cut -d' ' -f2-
}

order() {
	fastest_first /ls-lR.gz "$@"
}

# Param $1: the file
sum_of() {
	"${FETCH_SUM%%:*}sum" <"$1" | cut -d' ' -f1
}

# Param $1: the address, $2: the file it is loaded into
load() {
	if ! curl --silent --show-error --fail --location --connect-timeout "${FETCH_PATIENCE}" \
		--speed-limit "${FETCH_SLOWEST}" --speed-time "${FETCH_PATIENCE}" --output "$2" "$1"; then
		echo "[mirrors] ${1}: left, it broke off or stayed below ${FETCH_SLOWEST} bytes per second for ${FETCH_PATIENCE} s" >&2
		return 1
	fi
	if [[ "$(sum_of "$2")" != "${FETCH_SUM#*:}" ]]; then
		echo "[mirrors] ${1}: refused, its file does not have the pinned sum" >&2
		return 1
	fi
}

fetch() {
	local file="$1" address round
	local -a addresses=("${@:2}")
	[[ "${FETCH_SUM}" =~ ^sha(256:[0-9a-f]{64}|512:[0-9a-f]{128})$ ]] || {
		echo "[mirrors] ${file}: no pinned sum, so nothing is loaded" >&2
		return 2
	}
	if [[ -f "${file}" && "$(sum_of "${file}")" == "${FETCH_SUM#*:}" ]]; then
		chmod "${FETCH_MODE}" "${file}"
		echo "kept ${file}"
		return 0
	fi
	if ((${#addresses[@]} > 1)); then
		mapfile -t addresses < <(fastest_first "" "${addresses[@]}")
	fi
	part="$(mktemp "${file}.XXXXXX")"
	trap 'rm -f "${part}"' EXIT
	for ((round = 1; round <= FETCH_ROUNDS; round++)); do
		for address in "${addresses[@]}"; do
			if load "${address}" "${part}"; then
				chmod "${FETCH_MODE}" "${part}"
				mv "${part}" "${file}"
				echo "loaded ${file} from ${address}"
				return 0
			fi
		done
	done
	echo "[mirrors] ${file}: no address delivered it in ${FETCH_ROUNDS} rounds" >&2
	return 1
}

write_list() {
	awk '{ for (i = 1; i <= NF; i++) printf "%s\tpriority:%d\n", $i, ++rank }' >"$1.new"
	mv "$1.new" "$1"
}

rank() {
	local list
	local -a mirrors
	for list in "$@"; do
		mapfile -t mirrors < <(awk 'NF { print $1 }' "${list}")
		order "${mirrors[@]}" | write_list "${list}"
	done
}

setup() {
	local sources="/etc/apt/sources.list.d/ubuntu.sources"
	local mirrorlist="/etc/apt/ubuntu.mirrorlist"
	local ports_mirrorlist="/etc/apt/ubuntu-ports.mirrorlist"
	local program="/usr/local/libexec/infinito-apt-mirrors"
	local used="${mirrorlist}"
	[[ -f "${sources}" ]] || return 0

	: "${INFINITO_APT_UBUNTU_MIRRORS:?INFINITO_APT_UBUNTU_MIRRORS must be set}"
	: "${INFINITO_APT_UBUNTU_PORTS_MIRRORS:?INFINITO_APT_UBUNTU_PORTS_MIRRORS must be set}"
	write_list "${mirrorlist}" <<<"${INFINITO_APT_UBUNTU_MIRRORS}"
	write_list "${ports_mirrorlist}" <<<"${INFINITO_APT_UBUNTU_PORTS_MIRRORS}"
	sed -i -E \
		-e "s#^URIs: http://(archive|security)\.ubuntu\.com/ubuntu/?\$#URIs: mirror+file:${mirrorlist}#" \
		-e "s#^URIs: http://ports\.ubuntu\.com/ubuntu-ports/?\$#URIs: mirror+file:${ports_mirrorlist}#" \
		"${sources}"
	! grep -qF "mirror+file:${ports_mirrorlist}" "${sources}" || used="${ports_mirrorlist}"

	install -D -m 0755 "${BASH_SOURCE[0]}" "${program}"
	printf '%s\n' \
		'Acquire::http::Timeout "10";' \
		"APT::Update::Pre-Invoke { \"${program} rank ${used} || true\"; };" \
		>/etc/apt/apt.conf.d/80infinito-mirrors
}

(($#)) || set -- setup
case "$1" in
order) order "${@:2}" ;;
rank) rank "${@:2}" ;;
fetch) fetch "${@:2}" ;;
setup) setup ;;
*)
	echo "Usage: $0 [order <mirror>... | rank <list>... | fetch <file> <address>...]" >&2
	exit 2
	;;
esac
