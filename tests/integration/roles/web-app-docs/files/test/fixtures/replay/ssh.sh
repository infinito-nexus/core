#!/usr/bin/env bash
case "${*: -1}" in
*"bash -e -s"*)
	remote_bash="$(command -v bash)"
	PATH="${TARGET_BIN}:${PATH}" exec "${remote_bash}" -c "${*: -1}"
	;;
esac
