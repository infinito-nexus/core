#!/usr/bin/env bash
# Param $1: tasks prints the state and exit code of the swarm tasks as a manager sees them; containers prints the state and the last journal lines of the containers this node holds.
# Param $2..: `container ps --filter` values, each selecting the containers of one service.
# Param JOURNAL_LINES: journal lines printed per service. TASK_ROWS: swarm tasks printed per service. CALL_TIMEOUT: seconds one docker or journal call may take.
# Param REDACTOR: program text of redact.py. REDACTION_RULES: its rules document as JSON.
set -euo pipefail

: "${JOURNAL_LINES:?JOURNAL_LINES env var is required}"
: "${TASK_ROWS:?TASK_ROWS env var is required}"
: "${CALL_TIMEOUT:?CALL_TIMEOUT env var is required}"
: "${REDACTOR:?REDACTOR env var is required}"
: "${REDACTION_RULES:?REDACTION_RULES env var is required}"

SERVICE_FILTER="label=com.docker.swarm.service.name="
TASK_FORMAT='{{.ID}}|{{.Name}} node={{.Node}} desired={{.DesiredState}} current={{.CurrentState}} error={{.Error}}'
EXIT_FORMAT='{{.ID}}|exit={{with .Status.ContainerStatus}}{{.ExitCode}}{{else}}none{{end}} message={{.Status.Message}}'
STATE_FORMAT='{{.Name}} state={{.State.Status}} exit={{.State.ExitCode}} restarts={{.RestartCount}} health={{with .State.Health}}{{.Status}}{{else}}none{{end}} oom={{.State.OOMKilled}} started={{.State.StartedAt}} finished={{.State.FinishedAt}} error={{.State.Error}}'
PROBE_FORMAT='{{with .State.Health}}{{range .Log}}{{if .ExitCode}}failed health probe exit={{.ExitCode}}: {{println .Output}}{{end}}{{end}}{{end}}'
TERMINAL_SEQUENCE=$'(\x1b\\[|\xc2\x9b)[0-?]*[ -/]*[@-~]|(\x1b[]PX^_]|\xc2[\x90\x98\x9d\x9e\x9f])[^\x07\x1b]*(\x07|\x1b\\\\|\xc2\x9c)|\x1b[ -/]*[0-~]'
INVISIBLE=$'\xc2[\x80-\x9f\xad]|\xcd\x8f|\xd8\x9c|\xe1\x85[\x9f\xa0]|\xe1\x9e[\xb4\xb5]|\xe1\xa0[\x8b-\x8f]|\xe2\x80[\x8b-\x8f\xa8-\xae]|\xe2\x81[\xa0-\xaf]|\xe3\x85\xa4|\xef\xb8[\x80-\x8f]|\xef\xbb\xbf|\xef\xbe\xa0|\xef\xbf[\xb0-\xbb]|\xf3\xa0[\x80-\xbf][\x80-\xbf]'

bounded() {
	timeout "${CALL_TIMEOUT}" "$@"
}

indent() {
	sed '/^$/d; s/^/  /' <<<"$1"
}

report_tasks() {
	case "$1" in
	"${SERVICE_FILTER}"*) ;;
	*) return 0 ;;
	esac
	local service="${1#"${SERVICE_FILTER}"}" rows ids exits
	echo "tasks of ${service}"
	if ! rows="$(bounded container service ps --no-trunc --format "${TASK_FORMAT}" "${service}" 2>&1)"; then
		indent "the tasks are not readable: ${rows}"
		return 0
	fi
	rows="$(awk -v max="${TASK_ROWS}" 'NF && NR <= max' <<<"${rows}")"
	if [ -z "${rows}" ]; then
		indent "swarm holds no task of it"
		return 0
	fi
	mapfile -t ids < <(cut -d '|' -f 1 <<<"${rows}")
	if ! exits="$(bounded container inspect --type task --format "${EXIT_FORMAT}" "${ids[@]}" 2>&1)"; then
		indent "the exit codes are not readable: ${exits}"
		exits=""
	fi
	indent "$(awk -F '|' 'NR == FNR { exit_of[$1] = substr($0, length($1) + 2); next } { print substr($0, length($1) + 2), exit_of[$1] }' <(printf '%s\n' "${exits}") <(printf '%s\n' "${rows}"))"
}

report_containers() {
	local found ids states probes lines
	if ! found="$(bounded container ps -a --no-trunc --filter "$1" --format '{{.ID}}' 2>&1)"; then
		echo "the containers with ${1} are not readable: ${found}"
		return 0
	fi
	[ -n "${found}" ] || return 0
	mapfile -t ids <<<"${found}"
	echo "containers with ${1}"
	states="$(bounded container inspect --type container --format "${STATE_FORMAT}" "${ids[@]}" 2>&1)" || indent "a container is not readable"
	indent "${states}"
	probes="$(bounded container inspect --type container --format "${PROBE_FORMAT}" "${ids[@]}" 2>&1)" || indent "a health probe is not readable"
	indent "${probes}"
	echo "last ${JOURNAL_LINES} journal lines"
	if ! lines="$(bounded journalctl --no-pager --quiet --all --output=short-iso --lines="${JOURNAL_LINES}" "${ids[@]/#/CONTAINER_ID_FULL=}" 2>&1)"; then
		indent "the journal is not readable: ${lines}"
		return 0
	fi
	if [ -z "${lines}" ]; then
		indent "the journal holds no line of them"
		return 0
	fi
	indent "${lines}"
}

redact() {
	LC_ALL=C tr -d '\000-\006\010\013-\032\034-\037\177' |
		LC_ALL=C sed -E -e ':a' -e "s#${TERMINAL_SEQUENCE}|${INVISIBLE}##g" -e 'ta' \
			-e $'s#[\x07\x1b]##g' -e ':b' -e "s#${INVISIBLE}##g" -e 'tb' |
		python3 -I -X utf8 -c "${REDACTOR}" <(printf '%s' "${REDACTION_RULES}")
}

collect() {
	local target
	for target in "${@:2}"; do
		"report_$1" "${target}"
	done
	return 0
}

case "${1:-}" in
tasks | containers) ;;
*)
	echo "usage: diagnose.sh tasks|containers FILTER..." >&2
	exit 64
	;;
esac

if ! report="$(collect "$@" 2>&1 | redact)"; then
	echo "withheld, because the redaction failed on this node"
	exit 1
fi
[ -z "${report}" ] || printf '%s\n' "${report}"
