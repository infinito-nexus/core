#!/bin/sh
# Param: STUB_ROOT  directory of one run, with the state all runs share in STUB_ROOT/state
# Param: STUB_NODE  swarm node a call is meant for, unset for a single host
# Param: STUB_ROOT/state/break  text of the call that fails, empty for none
# Param: STUB_ROOT/state/running  exists while the server of the application runs
# Param: STUB_ROOT/state/stuck  exists while the service does not end when it is scaled to zero
# Param: STUB_ROOT/state/full  exists while no server starts beside a copy in the volume
# Param: STUB_ROOT/state/opened  control file a server changes once the helpers of a move go, missing without one
# Param: STUB_ROOT/state/late  what state/beside holds from then on, missing without a change
# Param: STUB_ROOT/state/planted  target of the link "assets" the server leaves in docker.moving when it stops, missing without one
# Param: STUB_ROOT/state/image  image of the container of the application
# Param: STUB_ROOT/state/beside  names of other containers on the volume
# Param: STUB_ROOT/state/service  image and placement of the service as JSON, missing without one
# Param: STUB_ROOT/state/tasks  "node-id image state" of the task that service runs
# Param: STUB_ROOT/state/history  states of the earlier tasks of that service
# Param: STUB_ROOT/state/swarm  "node-id host name" of every node of the swarm
# Param: STUB_ROOT/state/controls  extension control files of the new image
# Param: STUB_ROOT/state/extensions/DATABASE  extensions installed in DATABASE
set -eu

state="$(readlink -f "${STUB_ROOT}/state")"
here="${state}/nodes/${STUB_NODE:-localhost}"
printf '%s %s\n' "${STUB_NODE:-localhost}" "$*" >>"${STUB_ROOT}/calls"
broken="$(cat "${state}/break")"
if [ -n "${broken}" ]; then
	case "$*" in
	*"${broken}"*)
		echo "the stand-in broke '${broken}'" >&2
		exit 1
		;;
	esac
fi

case "$1 $2" in
"volume inspect")
	if [ ! -d "${here}/volume" ]; then
		echo "Error response from daemon: get $3: no such volume" >&2
		exit 1
	fi
	printf '[{"Name": "%s", "Mountpoint": "%s", "Options": null}]\n' "$3" "${here}/volume"
	;;
"info --format")
	awk -v name="${STUB_NODE}" '$2 == name { print $1 }' "${state}/swarm"
	;;
"node ls")
	cat "${state}/swarm"
	;;
"service inspect")
	if [ ! -f "${state}/service" ]; then
		echo "Error response from daemon: no such service: $3" >&2
		exit 1
	fi
	case "$*" in
	*Placement*) cat "${state}/service" ;;
	*--format*) awk '{ print $2 }' "${state}/tasks" ;;
	*) printf '[%s, "POSTGRES_PASSWORD=of-the-service"]\n' "$(cat "${state}/service")" ;;
	esac
	;;
"service ps")
	case "$*" in
	*desired-state=running*.Node*)
		if [ -f "${state}/running" ]; then
			cat "${state}/tasks"
		fi
		;;
	*)
		case "$*" in
		*desired-state=running*) ;;
		*) cat "${state}/history" ;;
		esac
		if [ -f "${state}/running" ]; then
			echo "Running 2 hours ago"
		fi
		;;
	esac
	;;
"service update")
	case "$*" in
	*"--replicas 0"*)
		if [ ! -f "${state}/stuck" ]; then
			rm -f "${state}/running"
		fi
		;;
	*)
		if [ -f "${state}/full" ] && [ -n "$(find "${state}" -name docker.moving)" ]; then
			case "$*" in
			*--detach*) ;;
			*)
				echo "the service did not converge" >&2
				exit 1
				;;
			esac
		fi
		touch "${state}/running"
		;;
	esac
	;;
"inspect --format")
	cat "${state}/image"
	;;
"ps --filter")
	cat "${state}/beside"
	;;
"image inspect")
	echo sha256:0
	;;
"ps --quiet")
	if [ -f "${state}/running" ]; then
		echo 0123456789ab
	fi
	;;
"exec -i")
	database=""
	for arg in "$@"; do
		case "${arg}" in
		PGDATABASE=*) database="${arg#PGDATABASE=}" ;;
		esac
	done
	if [ -n "${database}" ]; then
		cat "${state}/extensions/${database}"
	else
		ls "${state}/extensions"
	fi
	;;
"stop --time")
	rm -f "${state}/running"
	if [ -f "${state}/planted" ]; then
		stage="$(find "${state}/nodes" -name docker.moving)"
		ln -sfn "$(cat "${state}/planted")" "${stage}/assets"
	fi
	;;
"start "*)
	touch "${state}/running"
	;;
"run --rm")
	stage=""
	for arg in "$@"; do
		case "${arg}" in
		*:/move) stage="${arg%:/move}" ;;
		esac
	done
	if [ -z "${stage}" ]; then
		cat "${state}/controls"
		exit
	fi
	test -f "${stage}/old/global/pg_control"
	test -f "${stage}/assets/move_major.sh"
	mkdir -p "${stage}/new/global"
	echo 19 >"${stage}/new/PG_VERSION"
	echo new >"${stage}/new/global/pg_control"
	echo "[pg-move] VERIFIED: 2 databases"
	;;
"rm --force")
	if [ -f "${state}/opened" ]; then
		echo "opened again" >"$(cat "${state}/opened")"
	fi
	if [ -f "${state}/late" ]; then
		cp "${state}/late" "${state}/beside"
	fi
	;;
"run --detach") ;;
*)
	exit 64
	;;
esac
