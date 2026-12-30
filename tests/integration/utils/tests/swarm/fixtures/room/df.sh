#!/bin/sh
echo Avail
for path; do
	case "$path" in
	/docker) echo "${DOCKER_FREE_MIB}M" ;;
	/) echo "${RUNNER_FREE_MIB}M" ;;
	esac
done
