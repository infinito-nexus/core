#!/bin/bash
# shellcheck disable=SC2034
case "${1:-}" in
routine) age=2 ;;
*)
	echo "usage" >&2
	exit 64
	;;
esac
