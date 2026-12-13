#!/usr/bin/env bash
printf 'CALL %s\n' "$*" >>"${SSH_LOG}"
for arg in "$@"; do
	case "${arg}" in
	UserKnownHostsFile=*) cat "${arg#UserKnownHostsFile=}" >>"${SSH_LOG}" ;;
	esac
done
