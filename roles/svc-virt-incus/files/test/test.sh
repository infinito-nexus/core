#!/usr/bin/env bash
# shellcheck shell=bash
#
# Environment:
#   INCUS_API_ADDRESS              gateway:port where an instance reaches the Incus API
#   INCUS_API_ENABLED              services.incus.api.enabled
#   INCUS_LOCAL_API_ADDRESS        bridge gateway:port where this host reaches its own API, empty without a bridge
#   INCUS_INSTANCE_PROJECT_PREFIX  prefix of an instance's project
#   INCUS_INSTANCE_RECORDS         one name|type|cpu|memory|autostart|gpu|usb,...|char,...|image
#                                  record per declared instance, space separated
#   INCUS_SNAPSHOT_CERT_DIR        directory of the snapshot certificate inside an instance
#   INCUS_SNAPSHOT_CERT_PREFIX     name prefix of a snapshot certificate's trust entry
#   INCUS_SNAPSHOT_INSTANCES       instances with snapshot_certificate on, comma separated
#   INCUS_SNAPSHOT_OWNER_LINE      first line of the scriptlet the role writes
#   INCUS_SNAPSHOT_RESTORE_PREFIX  name prefix of a snapshot that asks the host helper for a restore
#   INCUS_STORAGE_POOL_NAME        storage pool of the device control instance
#   INCUS_WORKSPACES_ENABLED       services.incus.workspaces.enabled
#   CLI_DEADLINE                   epoch second the harness kills the script

set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FAILED=0
SNAPSHOT="cli-snapshot"
CONTROL="cli-device-control"
OTHER_INSTANCE="cli-snapshot-other"
MARKER="/root/cli-restore-marker"
WAIT_SECONDS=300
RESTORE_WAIT_SECONDS=180
read -r -a RECORDS <<<"${INCUS_INSTANCE_RECORDS}"

fail() {
	echo "[FAIL] $*" >&2
	FAILED=1
}

project_of() {
	printf '%s%s' "${INCUS_INSTANCE_PROJECT_PREFIX}" "$1"
}

status_of() {
	incus list "^$1\$" --project "$(project_of "$1")" --format csv --columns s 2>/dev/null
}

limit_of() {
	local limit=$(($(date +%s) + $1)) last=$((CLI_DEADLINE - 60))
	echo $((limit < last ? limit : last))
}

wait_running() {
	local limit
	limit="$(limit_of "${WAIT_SECONDS}")"
	until [ "$(status_of "$1")" = "RUNNING" ]; do
		[ "$(date +%s)" -lt "${limit}" ] || return 1
		sleep 2
	done
}

wait_agent() {
	local limit
	limit="$(limit_of "${WAIT_SECONDS}")"
	until incus exec --project "$(project_of "$1")" "$1" -- true >/dev/null 2>&1; do
		[ "$(date +%s)" -lt "${limit}" ] || return 1
		sleep 2
	done
}

in_instance() {
	local name="$1"
	shift
	incus exec --project "$(project_of "${name}")" "${name}" -- "$@"
}

usb_node() {
	local device
	for device in /sys/bus/usb/devices/*; do
		[ -f "${device}/idVendor" ] || continue
		if [ "$(cat "${device}/idVendor"):$(cat "${device}/idProduct")" = "$1" ]; then
			printf '/dev/bus/usb/%03d/%03d\n' "$(cat "${device}/busnum")" "$(cat "${device}/devnum")"
			return 0
		fi
	done
	return 1
}

check_limits() {
	local name="$1" type="$2" cpu="$3" memory="$4" autostart="$5" project
	project="$(project_of "${name}")"
	local want_type="CONTAINER"
	[ "${type}" = "virtual-machine" ] && want_type="VIRTUAL-MACHINE"
	[ "$(incus list "^${name}\$" --project "${project}" --format csv --columns t)" = "${want_type}" ] ||
		{ fail "${project}/${name} is no ${type}"; return 1; }
	[ "$(incus config get --project "${project}" "${name}" limits.cpu)" = "${cpu}" ] ||
		{ fail "${project}/${name} runs with limits.cpu $(incus config get --project "${project}" "${name}" limits.cpu), not ${cpu}"; return 1; }
	[ "$(incus config get --project "${project}" "${name}" limits.memory)" = "${memory}" ] ||
		{ fail "${project}/${name} runs with limits.memory $(incus config get --project "${project}" "${name}" limits.memory), not ${memory}"; return 1; }
	[ "$(incus config get --project "${project}" "${name}" boot.autostart)" = "${autostart}" ] ||
		{ fail "${project}/${name} has boot.autostart $(incus config get --project "${project}" "${name}" boot.autostart), not ${autostart}"; return 1; }
	if [ "${autostart}" = "true" ]; then
		wait_running "${name}" || { fail "${project}/${name} is $(status_of "${name}"), not RUNNING"; return 1; }
	fi
}

# shellcheck disable=SC2329,SC2317 # reached through the EXIT trap below, which shellcheck does not follow.
cleanup() {
	incus delete --force --project default "${CONTROL}" >/dev/null 2>&1
	incus delete --force --project default "${OTHER_INSTANCE}" >/dev/null 2>&1
	if [ -n "${ORIGINAL_SCRIPTLET+x}" ]; then
		incus config set authorization.scriptlet "${ORIGINAL_SCRIPTLET}" >/dev/null 2>&1
	fi
	[ -z "${MONITOR_PID:-}" ] || kill "${MONITOR_PID}" >/dev/null 2>&1
	[ -z "${WORK_DIR:-}" ] || rm -rf "${WORK_DIR}"
}
trap cleanup EXIT
WORK_DIR="$(mktemp -d)"

if [ "${#RECORDS[@]}" -eq 0 ]; then
	echo "[SKIP] services.incus.instances declares no instance, so the instance checks have nothing to run on"
else
	limits_ok=1
	for record in "${RECORDS[@]}"; do
		IFS='|' read -r name type cpu memory autostart _gpu _usb _chars _image <<<"${record}"
		check_limits "${name}" "${type}" "${cpu}" "${memory}" "${autostart}" || limits_ok=0
	done
	[ "${limits_ok}" -eq 1 ] && echo "[OK] instance exists with its limits"

	autostarted=()
	for record in "${RECORDS[@]}"; do
		IFS='|' read -r _name _type _cpu _memory autostart _rest <<<"${record}"
		[ "${autostart}" = "true" ] && autostarted+=("${record}")
	done
	if [ "${#autostarted[@]}" -gt 0 ]; then
		reboot_ok=1
		systemctl is-enabled --quiet incus.service || { fail "incus.service is not enabled, so after a host boot no daemon starts the autostart instances"; reboot_ok=0; }
		incus admin shutdown || { fail "incus admin shutdown failed"; reboot_ok=0; }
		systemctl start incus.service || { fail "the Incus daemon did not start again"; reboot_ok=0; }
		for record in "${autostarted[@]}"; do
			IFS='|' read -r name type cpu memory autostart _rest <<<"${record}"
			check_limits "${name}" "${type}" "${cpu}" "${memory}" "${autostart}" || reboot_ok=0
		done
		[ "${reboot_ok}" -eq 1 ] && echo "[OK] instance survives a reboot"
		for record in "${RECORDS[@]}"; do
			IFS='|' read -r name _type _cpu _memory autostart _rest <<<"${record}"
			[ "${autostart}" = "true" ] || incus start --project "$(project_of "${name}")" "${name}" ||
				fail "could not start ${name} again after the restart"
			if ! { wait_running "${name}" && wait_agent "${name}"; }; then
				fail "${name} is not back for the device checks after the restart"
			fi
		done
	else
		echo "[SKIP] no declared instance sets autostart, so nothing has to come back after a restart"
	fi

	allowed_nodes=()
	present_ok=1
	for record in "${RECORDS[@]}"; do
		IFS='|' read -r name type _cpu _memory _autostart gpu usb chars _image <<<"${record}"
		[ "${gpu}" = "true" ] && allowed_nodes+=(/dev/dri)
		IFS=',' read -r -a char_paths <<<"${chars}"
		for path in "${char_paths[@]}"; do
			allowed_nodes+=("${path}")
			in_instance "${name}" test -c "${path}" ||
				{ fail "${name} lacks its allowlisted character device ${path}"; present_ok=0; }
		done
		IFS=',' read -r -a usb_pairs <<<"${usb}"
		for pair in "${usb_pairs[@]}"; do
			if [ "${type}" = "container" ]; then
				node="$(usb_node "${pair}")" || { fail "the host has no USB device ${pair} to grant ${name}"; present_ok=0; continue; }
				allowed_nodes+=("${node}")
				in_instance "${name}" test -c "${node}" ||
					{ fail "${name} lacks its allowlisted USB device ${pair} at ${node}"; present_ok=0; }
			else
				# shellcheck disable=SC2016 # expands inside the instance, not here.
				in_instance "${name}" sh -c 'for d in /sys/bus/usb/devices/*; do [ -f "$d/idVendor" ] && echo "$(cat "$d/idVendor"):$(cat "$d/idProduct")"; done' |
					grep -qx "${pair}" || { fail "${name} lacks its allowlisted USB device ${pair}"; present_ok=0; }
			fi
		done
	done
	[ "${present_ok}" -eq 1 ] && [ "${#allowed_nodes[@]}" -gt 0 ] && echo "[OK] allowlisted devices present"

	absent_ok=1
	host_nodes=()
	for node in /dev/ttyUSB* /dev/ttyACM* /dev/video* /dev/dri/* /dev/bus/usb/*/*; do
		[ -c "${node}" ] && host_nodes+=("${node}")
	done
	for record in "${RECORDS[@]}"; do
		IFS='|' read -r name type _cpu _memory _autostart gpu _usb chars _image <<<"${record}"
		[ "${type}" = "container" ] || continue
		for node in "${host_nodes[@]}"; do
			case " ${allowed_nodes[*]} " in
			*" ${node} "*) continue ;;
			esac
			[ "${gpu}" = "true" ] && [ "${node#/dev/dri/}" != "${node}" ] && continue
			if in_instance "${name}" test -e "${node}"; then
				fail "${name} sees ${node}, which no instance declares"
				absent_ok=0
			fi
		done
	done
	first_image=""
	for record in "${RECORDS[@]}"; do
		IFS='|' read -r _name type _cpu _memory _autostart _gpu _usb _chars image <<<"${record}"
		[ "${type}" = "container" ] && first_image="${image}" && break
	done
	if [ -n "${first_image}" ] && [ "${#allowed_nodes[@]}" -gt 0 ]; then
		if incus launch "${first_image}" "${CONTROL}" --ephemeral --no-profiles --storage "${INCUS_STORAGE_POOL_NAME}" --project default >/dev/null; then
			for node in "${allowed_nodes[@]}"; do
				if incus exec --project default "${CONTROL}" -- test -e "${node}"; then
					fail "the control instance without devices sees ${node}"
					absent_ok=0
				fi
			done
		else
			fail "could not launch the control instance ${CONTROL} from ${first_image}"
			absent_ok=0
		fi
	fi
	[ "${absent_ok}" -eq 1 ] && echo "[OK] unlisted device absent"
fi

snapshot_check() {
	local name="$1" project other="" other_project="default" fingerprint expected asked restore_ok=1 image="" candidate candidate_image
	project="$(project_of "${name}")"
	for record in "${RECORDS[@]}"; do
		IFS='|' read -r candidate _type _cpu _memory _autostart _gpu _usb _chars candidate_image <<<"${record}"
		if [ "${candidate}" = "${name}" ]; then
			image="${candidate_image}"
		elif [ -z "${other}" ]; then
			other="${candidate}"
			other_project="$(project_of "${candidate}")"
		fi
	done
	if [ -z "${other}" ]; then
		other="${OTHER_INSTANCE}"
		incus init "${image}" "${other}" --no-profiles --storage "${INCUS_STORAGE_POOL_NAME}" --project default >/dev/null ||
			{ fail "could not create ${other}, the second instance the refusal is proven on"; return; }
	fi
	incus info --project "${other_project}" "${other}" >/dev/null 2>&1 ||
		{ fail "${other_project}/${other} does not exist, so a refusal on it would prove nothing"; return; }
	wait_agent "${name}" || { fail "${name} never answered incus exec"; return; }
	in_instance "${name}" sh -c 'command -v curl >/dev/null || (apt-get update -qq && apt-get install -y -qq curl)' >/dev/null 2>&1 ||
		{ fail "${name} has no curl to drive the API from inside"; return; }
	fingerprint="$(incus query '/1.0/certificates?recursion=1' |
		python3 -c 'import json, sys; print(next(c["fingerprint"] for c in json.load(sys.stdin) if c["name"] == sys.argv[1]))' "${INCUS_SNAPSHOT_CERT_PREFIX}${name}")" ||
		{ fail "no trust entry ${INCUS_SNAPSHOT_CERT_PREFIX}${name}"; return; }

	ORIGINAL_SCRIPTLET="$(incus config get authorization.scriptlet)"
	local header="def authorize(details, object, entitlement):"
	local logging="${ORIGINAL_SCRIPTLET/"${header}"/"${header}"$'\n'"    log_info(\"cli-authz \" + details.Username + \" \" + object + \" \" + entitlement)"}"
	incus config set authorization.scriptlet "${logging}" || { fail "could not install the logging scriptlet"; return; }
	incus monitor --type=logging --loglevel=info >"${WORK_DIR}/monitor.log" 2>&1 &
	MONITOR_PID=$!
	sleep 2

	local args=("${INCUS_API_ADDRESS}" "${project}" "${name}" "${INCUS_SNAPSHOT_CERT_DIR}" "${SNAPSHOT}" "${other_project}" "${other}" "${INCUS_SNAPSHOT_RESTORE_PREFIX}" "${INCUS_STORAGE_POOL_NAME}")
	own="$(in_instance "${name}" sh -s -- own "${args[@]}" <"${here}/snapshot.sh")"
	echo "${own}"
	refused="$(in_instance "${name}" sh -s -- refused "${args[@]}" <"${here}/snapshot.sh")"
	echo "${refused}"
	in_instance "${name}" touch "${MARKER}" || restore_ok=0
	request="$(in_instance "${name}" sh -s -- restore "${args[@]}" <"${here}/snapshot.sh")"
	echo "${request}"
	[ "${request}" = "request 202" ] || { fail "${name} could not file its restore request"; restore_ok=0; }
	local deadline restored=0
	deadline="$(limit_of "${RESTORE_WAIT_SECONDS}")"
	while [ "$(date +%s)" -lt "${deadline}" ]; do
		if ! incus snapshot list "${name}" --project "${project}" --format csv --columns n | grep -qxF "${INCUS_SNAPSHOT_RESTORE_PREFIX}${SNAPSHOT}" &&
			wait_running "${name}" && wait_agent "${name}" && ! in_instance "${name}" test -e "${MARKER}"; then
			restored=1
			break
		fi
		sleep 10
	done
	if [ "${restored}" -ne 1 ]; then
		fail "the restore helper did not restore ${name} to ${SNAPSHOT} within ${RESTORE_WAIT_SECONDS}s"
		restore_ok=0
	fi
	incus snapshot delete "${name}" "${SNAPSHOT}" --project "${project}" ||
		fail "could not delete ${SNAPSHOT} of ${name} as root"

	kill "${MONITOR_PID}" >/dev/null 2>&1
	MONITOR_PID=""
	incus config set authorization.scriptlet "${ORIGINAL_SCRIPTLET}" || fail "could not restore the deployed scriptlet"
	unset ORIGINAL_SCRIPTLET

	local manage_ok=1
	for expected in "create 202" "list 200" "present 200"; do
		printf '%s\n' "${own}" | grep -qx "${expected}" ||
			{ fail "${name}: expected '${expected}' from its own snapshot calls"; manage_ok=0; }
	done
	[ "${restore_ok}" -eq 1 ] || manage_ok=0
	[ "${manage_ok}" -eq 1 ] && echo "[OK] snapshot certificate manages own snapshots"

	local refused_ok=1
	local call status
	for call in other other_snapshot config put_config restore_put files_get files_post console exec state backup create volume delete snapshot_delete snapshot_rename snapshot_edit; do
		case "${call}" in
		other | other_snapshot) status="(403|404)" ;;
		*) status="403" ;;
		esac
		printf '%s\n' "${refused}" | grep -qxE "${call} ${status}" ||
			{ fail "${name}: expected ${status} for ${call}, got: $(printf '%s\n' "${refused}" | grep "^${call} ")"; refused_ok=0; }
	done
	[ "${refused_ok}" -eq 1 ] && echo "[OK] snapshot certificate refused elsewhere"

	asked="$(grep -oE "cli-authz ${fingerprint} [^ \"]+ [a-z_]+" "${WORK_DIR}/monitor.log" | cut -d' ' -f3- | sort -u)"
	local pairs_ok=1 entitlement
	for entitlement in $(printf '%s\n' "${logging}" | sed -n 's/^PROJECT_ENTITLEMENTS = \[\(.*\)\]$/\1/p' | tr -d '",'); do
		expected="project:${project} ${entitlement}"
		printf '%s\n' "${asked}" | grep -qxF "${expected}" || { fail "the scriptlet was never asked '${expected}'"; pairs_ok=0; }
	done
	for entitlement in $(printf '%s\n' "${logging}" | sed -n 's/^INSTANCE_ENTITLEMENTS = \[\(.*\)\]$/\1/p' | tr -d '",') can_manage_snapshots; do
		expected="instance:${project}/${name} ${entitlement}"
		printf '%s\n' "${asked}" | grep -qxF "${expected}" || { fail "the scriptlet was never asked '${expected}'"; pairs_ok=0; }
	done
	printf '%s\n' "${asked}" | sed 's/^/asked: /'
	[ "${restore_ok}" -eq 1 ] || pairs_ok=0
	[ "${pairs_ok}" -eq 1 ] && echo "[OK] scriptlet objects and entitlements match the template"
}

IFS=',' read -r -a SNAPSHOT_NAMES <<<"${INCUS_SNAPSHOT_INSTANCES}"
for name in "${SNAPSHOT_NAMES[@]}"; do
	snapshot_check "${name}"
done

if [ "${#SNAPSHOT_NAMES[@]}" -eq 0 ]; then
	[ "$(incus config get authorization.scriptlet | head -n 1)" != "${INCUS_SNAPSHOT_OWNER_LINE}" ] ||
		fail "the role's scriptlet stays although no instance opts in to snapshot_certificate"
	workspace="$(incus project list --format csv --columns n | grep -m1 '^ws-')"
	if [ "${INCUS_WORKSPACES_ENABLED}" = "true" ] && [ "${INCUS_API_ENABLED}" = "true" ] && [ -n "${workspace}" ] && [ -n "${INCUS_LOCAL_API_ADDRESS}" ]; then
		openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 -noenc -keyout "${WORK_DIR}/ws.key" \
			-out "${WORK_DIR}/ws.crt" -subj "/CN=cli-${workspace}" -days 1 >/dev/null 2>&1
		incus config trust add-certificate "${WORK_DIR}/ws.crt" --name "cli-${workspace}" --restricted --projects "${workspace}" ||
			fail "could not trust a restricted certificate for ${workspace}"
		status="$(curl -sk --connect-timeout 5 --max-time 30 -o /dev/null -w '%{http_code}' --cert "${WORK_DIR}/ws.crt" --key "${WORK_DIR}/ws.key" \
			-X POST -H 'Content-Type: application/json' \
			-d '{"name": "cli-ws-probe", "type": "virtual-machine", "source": {"type": "none"}}' \
			"https://${INCUS_LOCAL_API_ADDRESS}/1.0/instances?project=${workspace}")"
		created=0
		for _try in $(seq 1 30); do
			incus info --project "${workspace}" cli-ws-probe >/dev/null 2>&1 && created=1 && break
			sleep 1
		done
		incus delete --force --project "${workspace}" cli-ws-probe >/dev/null 2>&1
		incus config trust remove "$(openssl x509 -in "${WORK_DIR}/ws.crt" -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':' | tr 'A-F' 'a-f')" >/dev/null 2>&1
		if [ "${status}" = "202" ] && [ "${created}" -eq 1 ]; then
			echo "[OK] workspace certificates unchanged without opt-in"
		else
			fail "a restricted certificate of ${workspace} could not create an instance there (HTTP ${status})"
		fi
	else
		echo "[SKIP] no workspace project, API or host bridge on this host, so the workspace certificate check has nothing to run on"
	fi
fi

exit "${FAILED}"
