#!/usr/bin/env bash
printf 'docker %s\n' "$*" >>"${STUB_LOG}"
case "$1" in
image)
	[ -z "${STUB_IMAGE_MISSING:-}" ] || exit 1
	printf 'sha256:parent\n'
	;;
builder)
	[ "$3" = "--help" ] && printf '      --max-used-space bytes\n'
	;;
inspect)
	[ -n "${STUB_RUNNER_STATE:-}" ] || exit 1
	case "$*" in
	*State.Running*) printf '%s\n' "${STUB_RUNNER_STATE}" ;;
	*Labels*) printf '%s\n' "${STUB_RUNNER_ROOTS}" ;;
	esac
	;;
compose)
	case "$*" in *" ps -q infinito"*) printf '%s' "${STUB_COMPOSE_PS:-}" ;; esac
	;;
esac
exit 0
