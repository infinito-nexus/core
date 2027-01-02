#!/usr/bin/env bash
# Param INFINITO_DNF_FEDORA_MIRRORS: on Fedora, the https mirrors dnf asks in this order.
set -euo pipefail

shopt -s nullglob
repos=(/etc/yum.repos.d/*.repo)
if [[ ${#repos[@]} -eq 0 ]]; then
	exit 0
fi

upstream='https://mirror.stream.centos.org'

# Param: $1 repo id as the metalink query spells it, $2 directory on the upstream
for_repo() {
	sed -i -E \
		"s#^metalink=https?://mirrors\\.centos\\.org/metalink\\?repo=centos-$1-([^-&]+)-stream.*#baseurl=$upstream/\\1-stream/$2/\\\$basearch/os/#" \
		"${repos[@]}"
}

for_repo baseos BaseOS
for_repo appstream AppStream

sed -i -E \
	"s#^metalink=https?://mirrors\\.centos\\.org/metalink\\?repo=centos-extras-sig-extras-common-([^-&]+)-stream.*#baseurl=$upstream/SIGs/\\1-stream/extras/\\\$basearch/extras-common/#" \
	"${repos[@]}"

# Param: $1 repo file, $2... mirrors without a trailing slash
pin_fedora() {
	local file="$1" path="" line
	local -a urls
	shift
	while IFS= read -r line || [[ -n "${line}" ]]; do
		case "${line}" in
		\[*) path='' ;;
		'#baseurl=http://download.example/pub/fedora/linux/'*) path="${line#*/pub/fedora/linux/}" ;;
		'metalink=https://mirrors.fedoraproject.org/'*)
			if [[ -n "${path}" ]]; then
				urls=("${@/%//${path}}")
				line="baseurl=${urls[*]}"
			fi
			;;
		esac
		printf '%s\n' "${line}"
	done <"${file}" >"${file}.new"
	mv "${file}.new" "${file}"
}

if grep -q '^ID=fedora$' /etc/os-release; then
	: "${INFINITO_DNF_FEDORA_MIRRORS:?INFINITO_DNF_FEDORA_MIRRORS must be set}"
	read -r -a mirrors <<<"${INFINITO_DNF_FEDORA_MIRRORS}"
	for mirror in "${mirrors[@]}"; do
		if [[ "${mirror}" != https://* ]]; then
			echo "ERROR: ${mirror} is not https, and Fedora signs its packages but not its package lists" >&2
			exit 1
		fi
	done
	for repo in "${repos[@]}"; do
		pin_fedora "${repo}" "${mirrors[@]%/}"
	done
	if grep -E '^metalink=.*repo=(fedora-|updates-released-f)[$]releasever' "${repos[@]}" >&2; then
		echo "ERROR: these lines still leave Fedora with one source, because their baseurl template is gone" >&2
		exit 1
	fi
	printf '%s\n' 'minrate=100k' 'timeout=15' >>/etc/dnf/dnf.conf
fi
