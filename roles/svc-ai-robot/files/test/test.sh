#!/usr/bin/env bash
# shellcheck shell=bash
#
# Env (rendered into test.env from templates/test.env.j2):
#   ROBOT_AGENT_CONTAINER  container of the embodied agent
#   ROBOT_DEVICES          ROBOT_DEVICE_ALLOWLIST, comma separated
#   ROBOT_FOREIGN_APPS     web apps on this host and on its Incus parent, comma separated
#   ROBOT_ISOLATION        services.robot.isolation

set -uo pipefail

FAILED=0

fail() {
	echo "[FAIL] $*" >&2
	FAILED=1
}

[ "$(container docker inspect --type container -f '{{.State.Running}}' "${ROBOT_AGENT_CONTAINER}")" = "true" ] ||
	fail "${ROBOT_AGENT_CONTAINER} does not run"

IFS=',' read -r -a devices <<<"${ROBOT_DEVICES}"
for device in "${devices[@]}"; do
	# nocheck: container-exec-resolver  agent container named by the agent role's config
	container exec "${ROBOT_AGENT_CONTAINER}" test -e "${device}" ||
		fail "${ROBOT_AGENT_CONTAINER} lacks its allowlisted device ${device}"
done
# nocheck: container-exec-resolver  agent container named by the agent role's config
container exec "${ROBOT_AGENT_CONTAINER}" ls -1 /dev

case "${ROBOT_ISOLATION}" in
incus-vm)
	[ "$(systemd-detect-virt --vm)" != "none" ] || fail "the incus-vm flavor runs outside a virtual machine"
	;;
incus-container)
	[ "$(systemd-detect-virt --container)" = "lxc" ] || fail "the incus-container flavor runs outside an Incus container"
	;;
kata)
	runtime="$(container docker inspect --type container -f '{{.HostConfig.Runtime}}' "${ROBOT_AGENT_CONTAINER}")"
	[ "${runtime}" = "kata" ] || fail "the kata flavor runs ${ROBOT_AGENT_CONTAINER} under '${runtime}'"
	;;
docker)
	[ -z "${ROBOT_FOREIGN_APPS}" ] || fail "the docker flavor deployed next to ${ROBOT_FOREIGN_APPS}"
	;;
*)
	fail "unknown flavor ${ROBOT_ISOLATION}"
	;;
esac

if [ "${FAILED}" -eq 0 ] && [ "${ROBOT_ISOLATION}" != "docker" ] && [ -n "${ROBOT_FOREIGN_APPS}" ]; then
	echo "[OK] isolated flavor admitted next to a web app"
fi
[ "${FAILED}" -eq 0 ] && echo "[OK] ${ROBOT_AGENT_CONTAINER} embodies the device in the ${ROBOT_ISOLATION} flavor"
exit "${FAILED}"
