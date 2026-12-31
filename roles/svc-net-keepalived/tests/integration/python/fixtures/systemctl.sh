#!/usr/bin/env bash
# Env:
#   LAB_SERVER  directory of the server with keepalived.conf, the state and the
#               markers no-unit (not installed) and no-reload (a reload fails)
set -euo pipefail

: "${LAB_SERVER:?}"
pid_file="${LAB_SERVER}/unit.pid"

running() {
	[[ -s "${pid_file}" ]] && kill -0 "$(<"${pid_file}")" 2>/dev/null
}

arguments=()
for argument in "$@"; do
	[[ "${argument}" == -* ]] || arguments+=("${argument}")
done
echo "${arguments[*]}" >>"${LAB_SERVER}/systemctl.log"

if [[ -e "${LAB_SERVER}/no-unit" && "${arguments[0]}" != daemon-reload ]]; then
	echo "LoadState=not-found"
	[[ "${arguments[0]}" == show ]]
	exit
fi

case "${arguments[0]}" in
show)
	echo "LoadState=loaded"
	if running; then
		echo "ActiveState=active"
	else
		echo "ActiveState=inactive"
	fi
	;;
is-active)
	running
	;;
is-enabled)
	if [[ -e "${LAB_SERVER}/enabled" ]]; then
		echo enabled
	else
		echo disabled
		exit 1
	fi
	;;
enable)
	touch "${LAB_SERVER}/enabled"
	;;
disable)
	rm "${LAB_SERVER}/enabled"
	;;
start)
	setsid keepalived --dont-fork --log-console --vrrp \
		--use-file "${LAB_SERVER}/keepalived.conf" \
		--pid "${LAB_SERVER}/keepalived.pid" \
		--vrrp_pid "${LAB_SERVER}/vrrp.pid" \
		</dev/null >>"${LAB_SERVER}/keepalived.log" 2>&1 &
	echo "$!" >"${pid_file}"
	;;
reload)
	if [[ -e "${LAB_SERVER}/no-reload" ]]; then
		echo "systemctl.sh: the reload fails" >&2
		exit 1
	fi
	kill -HUP "$(<"${pid_file}")"
	;;
stop)
	kill -TERM "$(<"${pid_file}")"
	while running; do
		sleep 0.05
	done
	rm "${pid_file}"
	;;
daemon-reload) ;;
*)
	echo "systemctl.sh: unknown command: ${arguments[*]}" >&2
	exit 1
	;;
esac
