#!/usr/bin/env bash
#
# Param: $1 seconds each package manager call may take, $2 the host's package manager (dnf, dnf5, apt or pacman), $3... the container runtime packages.
# Prints RECONCILED when it acted, UNCHANGED when the runtime was current and consistent.
set -euo pipefail

STOP_TIMEOUT=120
RESTART_TIMEOUT=120
ACTIVE_TIMEOUT=60

package_timeout="$1"
manager="$2"
shift 2
packages=("$@")

# Param: $1 unit name
# Prints the unit's ActiveEnterTimestampMonotonic, or nothing for a unit systemd
# does not know, which answers 0.
started() {
	local value
	value="$(systemctl show --property=ActiveEnterTimestampMonotonic --value "$1")"
	case "${value}" in
	'' | 0) return 0 ;;
	*) printf '%s' "${value}" ;;
	esac
}

docker_active() {
	[ "$(systemctl is-active docker.service || true)" = "active" ]
}

start_docker() {
	timeout "${RESTART_TIMEOUT}" systemctl start docker.service || true # nocheck: shell-or-true -- a start rc says nothing about dockerd being up; the is-active poll below is the authority and fatals
	for _ in $(seq "${ACTIVE_TIMEOUT}"); do
		docker_active && return 0
		sleep 1
	done
	docker_active
}

restore_docker() {
	trap - EXIT HUP INT TERM PIPE
	start_docker || echo "FAILURE: docker.service is not running after the reap; this node cannot start containers" >&2
}

# Param: $1 failure message
fail() {
	echo "FAILURE: $1" >&2
	exit 1
}

stop_docker() {
	local rc=0
	systemctl stop docker.socket 2>/dev/null || true # nocheck: shell-or-true -- the socket unit is absent on distros that ship docker without it; the docker unit below is stopped unconditionally
	timeout "${STOP_TIMEOUT}" systemctl stop docker.service || rc=$?
	if [ "${rc}" -ne 0 ]; then
		fail "could not stop docker.service (rc ${rc})"
	fi
}

upgrade_available() {
	local rc=0 plan check=check-update
	case "${manager}" in
	dnf | dnf5)
		[ "${manager}" = dnf ] || check="check-upgrade"
		timeout "${package_timeout}" "${manager}" --quiet "${check}" "${packages[@]}" >/dev/null || rc=$?
		case "${rc}" in
		100) return 0 ;;
		0) return 1 ;;
		*) fail "${manager} ${check} failed (rc ${rc})" ;;
		esac
		;;
	apt)
		plan="$(timeout "${package_timeout}" apt-get --simulate --only-upgrade --allow-change-held-packages install "${packages[@]}")" || rc=$?
		[ "${rc}" -eq 0 ] || fail "apt-get could not plan the runtime upgrade (rc ${rc})"
		grep -q '^Inst ' <<<"${plan}"
		;;
	pacman)
		timeout "${package_timeout}" pacman --query --upgrades --quiet "${packages[@]}" >/dev/null
		;;
	*)
		fail "no runtime upgrade for package manager ${manager}"
		;;
	esac
}

download_runtime() {
	case "${manager}" in
	dnf | dnf5)
		timeout "${package_timeout}" "${manager}" --assumeyes upgrade --downloadonly "${packages[@]}"
		;;
	apt)
		timeout "${package_timeout}" apt-get --assume-yes --download-only --only-upgrade --allow-change-held-packages install "${packages[@]}"
		;;
	pacman)
		timeout "${package_timeout}" pacman --sync --downloadonly --noconfirm "${packages[@]}"
		;;
	esac
}

refresh_metadata() {
	case "${manager}" in
	dnf | dnf5)
		timeout "${package_timeout}" "${manager}" clean metadata
		;;
	apt)
		timeout "${package_timeout}" apt-get update
		;;
	esac
}

install_runtime() {
	case "${manager}" in
	dnf | dnf5)
		timeout "${package_timeout}" "${manager}" --assumeyes --cacheonly upgrade "${packages[@]}"
		;;
	apt)
		DEBIAN_FRONTEND=noninteractive timeout "${package_timeout}" apt-get --assume-yes --no-download --only-upgrade --allow-change-held-packages \
			-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold install "${packages[@]}"
		;;
	pacman)
		timeout "${package_timeout}" pacman --sync --noconfirm "${packages[@]}"
		;;
	esac
}

orphans=()
containerd_started="$(started containerd.service)"
if [ -n "${containerd_started}" ]; then
	scopes="$(systemctl list-units 'docker-*.scope' --state=active --no-legend --plain | awk '{print $1}')"
	while read -r scope; do
		[ -n "${scope}" ] || continue
		scope_started="$(started "${scope}")"
		[ -n "${scope_started}" ] || continue
		if [ "${scope_started}" -lt "${containerd_started}" ]; then
			orphans+=("${scope}")
		fi
	done <<<"${scopes}"
fi

upgrade=0
if upgrade_available; then
	upgrade=1
	rc=0
	download_runtime >&2 || rc=$?
	if [ "${rc}" -ne 0 ]; then
		[ "${manager}" != pacman ] || fail "could not download ${packages[*]} (rc ${rc})"
		echo "download of ${packages[*]} failed (rc ${rc}), refreshing the metadata once" >&2
		rc=0
		refresh_metadata >&2 || rc=$?
		[ "${rc}" -eq 0 ] || fail "could not refresh the package metadata (rc ${rc})"
		download_runtime >&2 || rc=$?
		[ "${rc}" -eq 0 ] || fail "could not download ${packages[*]} (rc ${rc})"
	fi
fi

if [ "${#orphans[@]}" -eq 0 ] && [ "${upgrade}" -eq 0 ]; then
	if [ -z "${containerd_started}" ]; then
		echo "UNCHANGED: no running containerd to compare against"
	else
		echo "UNCHANGED: the runtime is current and no container scope outlived containerd"
	fi
	exit 0
fi

trap restore_docker EXIT
trap 'exit 1' HUP INT TERM PIPE
stop_docker

if [ "${upgrade}" -eq 1 ]; then
	rc=0
	install_runtime >&2 || rc=$?
	if [ "${rc}" -ne 0 ]; then
		fail "could not upgrade ${packages[*]} (rc ${rc})"
	fi
	stop_docker
fi

reaped=()
for scope in "${orphans[@]}"; do
	rc=0
	timeout "${STOP_TIMEOUT}" systemctl stop "${scope}" || rc=$?
	if [ "${rc}" -eq 5 ]; then
		continue
	fi
	if [ "${rc}" -ne 0 ]; then
		fail "could not stop ${scope} (rc ${rc})"
	fi
	if [ "$(systemctl is-active "${scope}" || true)" = "active" ]; then
		fail "${scope} is still active after being stopped"
	fi
	reaped+=("${scope}")
done

rc=0
timeout "${RESTART_TIMEOUT}" systemctl restart containerd.service || rc=$?
if [ "${rc}" -ne 0 ]; then
	fail "could not restart containerd.service (rc ${rc})"
fi

start_docker || fail "docker.service did not come back after the reap"
trap - EXIT HUP INT TERM PIPE

summary="containerd and dockerd restarted"
if [ "${upgrade}" -eq 1 ]; then
	summary="${packages[*]} upgraded, ${summary}"
fi
if [ "${#orphans[@]}" -eq 0 ]; then
	echo "RECONCILED: ${summary}"
elif [ "${#reaped[@]}" -eq 0 ]; then
	echo "RECONCILED: every orphaned scope had already gone away, ${summary}"
else
	echo "RECONCILED: ${#reaped[@]} orphaned container scope(s) reaped, ${summary}"
fi
