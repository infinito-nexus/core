#!/usr/bin/env bash
case "$1 $2" in
"stack services") printf '%s' "${STACK_SERVICES}" ;;
"service inspect")
	case "$4" in
	*UpdatedAt*) printf '%s' "${SERVICE_UPDATED_AT}" ;;
	*StartedAt*)
		[ -n "${INSPECT_STARTEDAT_FAILS}" ] && exit 1
		printf '%s' "${SERVICE_INSPECT}"
		;;
	*) printf '%s' "${SERVICE_INSPECT_PLAIN:-${SERVICE_INSPECT}}" ;;
	esac
	;;
"service ps")
	case "$*" in
	*'desired-state=running'*)
		printf '%s' "${SERVICE_RUNNING}" | awk -F'|' -v s="$3" '$1 == s { print $2 }'
		;;
	*'{{.Name}}|{{.CurrentState}}|{{.Error}}'*)
		[ -n "${ERRORS_UNREADABLE}" ] && exit 1
		printf '%s' "${SERVICE_ERRORS}" | awk -v s="${!#}." 'index($0, s) == 1'
		;;
	*) printf '%s' "${SERVICE_PS}" ;;
	esac
	;;
esac
exit 0
