#!/bin/sh
name="${0##*/}"
step="${name}"
case "${name}" in
python3)
	if [ "$1" = -I ]; then shift; fi
	step="${1##*/}"
	if [ "${step}" = monitor.py ]; then step="$2"; fi
	if [ "${step}" = inventory-key ]; then printf 'ws.example.org\n' >"$4"; fi
	if [ "${step}" = inventory_guard.py ]; then cat >/dev/null; fi
	;;
ansible)
	step=copy
	printf '%s\n' "$*" >>"${RECORD}.ansible"
	tree=""
	while [ "$#" -gt 0 ]; do
		case "$1" in
		--list-hosts) step=list-hosts ;;
		-t) step=push tree="$2" ;;
		esac
		shift
	done
	;;
git)
	step="git-$1"
	for last; do :; done
	;;
esac
if [ "${MONITOR_UNDO:-}" = 1 ]; then step="undo-${MONITOR_ACTION}-${step}"; fi
echo "${step}" >>"${RECORD}"
if [ "${step}" = "${SIGNAL_AT}" ]; then kill -"${SIGNAL}" "${PPID}"; fi
if [ "${step}" = "${FAIL}" ] && [ ! -e "${RECORD}.failed" ]; then
	: >"${RECORD}.failed"
	echo "${step} failed here"
	exit "${FAIL_CODE}"
fi
case "${step}" in
keep) exit "${KEEP}" ;;
list-hosts) printf '  hosts (1):\n    prometheus\n' ;;
copy | undo-remove-copy | undo-remove-push) printf 'prometheus | CHANGED => {\n    "changed": true\n}\n' ;;
push)
	mkdir -p "${tree}"
	printf '{}' >"${tree}/prometheus"
	printf 'prometheus | CHANGED => {\n    "rc": 0\n}\n'
	;;
result) printf '{"host": "target"}\n' ;;
refuse)
	printf '{"refused": "%s"}\n' "$3"
	exit 2
	;;
ansible-inventory) printf '{}\n' ;;
git-rev-parse) echo "${INVENTORY_COMMIT}" ;;
git-clone)
	mkdir -p "${last}"
	printf 'all: {}\n' >"${last}/devices.yml"
	if [ -n "${LINK}" ]; then ln -s devices.yml "${last}/${LINK}"; fi
	;;
esac
