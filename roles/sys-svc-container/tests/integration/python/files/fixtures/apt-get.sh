#!/usr/bin/env bash
# Param: STUB_INDEX (env) - package index folder: `update` writes the sources it read into `fresh`,
#   `install` needs that file, no file `stale`, and docker's source for a package of docker.
# Param: STUB_ROOT (env) - folder that holds etc/apt/sources.list.d.
# Param: STUB_LOG (env) - file that receives one line per call.
# Param: STUB_FAILING (env) - regular expression of the logged lines that fail; empty for none.
shopt -s nullglob
call="apt-get$(printf ' %q' "$@")"
printf '%s\n' "${call}" >>"${STUB_LOG:?}"
[[ -z "${STUB_FAILING?}" || ! "${call}" =~ ${STUB_FAILING} ]] || exit 100
case "$1" in
update) cat /dev/null "${STUB_ROOT:?}"/etc/apt/sources.list.d/*.list >"${STUB_INDEX:?}/fresh" ;;
install)
	[[ -e "${STUB_INDEX:?}/fresh" && ! -e "${STUB_INDEX}/stale" ]] || exit 100
	[[ "${call}" != *docker-ce* || "$(<"${STUB_INDEX}/fresh")" == *download.docker.com* ]] || exit 100
	;;
esac
