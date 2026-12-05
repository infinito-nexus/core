#!/usr/bin/env bash
case "$3" in
cache-name)
	case "$4" in
	package) echo "$STUB_NEXUS" ;;
	*) echo "$STUB_FRONTEND" ;;
	esac
	;;
cache-port) [[ "$4 $5" == "package http" ]] && echo "$STUB_NEXUS_PORT" ;;
running) [[ -z "$STUB_RUNNER_DOWN" ]] || exit "$STUB_RUNNER_DOWN_EXIT" ;;
docker)
	[[ -z "$STUB_RUNNER_DOWN" ]] || exit 1
	shift 3
	exec docker "$@"
	;;
esac
