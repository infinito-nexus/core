#!/usr/bin/env bash
# Param $1: "order" prints the mirrors that follow, fastest first; "rank" puts the fastest first in the mirror lists that follow; nothing points an Ubuntu image at the mirrors of the environment and ranks them before every apt update.
# Param $2...: the mirrors for "order", the files for "rank". Their order decides between mirrors that are equally fast.
# Param INFINITO_APT_UBUNTU_MIRRORS, INFINITO_APT_UBUNTU_PORTS_MIRRORS: without a mode, the mirrors of the image.
set -euo pipefail

bytes_per_second() {
	local code rate
	if ! read -r code rate < <(curl --silent --location --output /dev/null --max-time 5 --range 0-524287 \
		--write-out '%{http_code} %{speed_download}\n' "${1%/}/ls-lR.gz") || [[ "${code}" != 20[06] ]]; then
		rate=0
	fi
	echo "[mirrors] ${1}: ${rate%.*} bytes per second" >&2
	echo "${rate%.*}"
}

order() {
	local mirror
	for mirror in "$@"; do
		printf '%s %s\n' "$(bytes_per_second "${mirror}")" "${mirror}"
	done | sort --stable --key=1,1nr | cut -d' ' -f2-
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
setup) setup ;;
*)
	echo "Usage: $0 [order <mirror>... | rank <list>...]" >&2
	exit 2
	;;
esac
