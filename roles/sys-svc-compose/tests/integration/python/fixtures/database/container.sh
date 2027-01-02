#!/bin/sh
# Param: STUB_ROOT  the directory of the run, in which every call is added to the file calls
# Param: states  a file in it with one state per line: how many looks it lasts, the last one for good, then what a look finds: status, health and restarts, or gone, or silent
echo "$*" >>"${STUB_ROOT}/calls"
[ "$1 $2 $3" = "inspect --type container" ] || exit 2
looks="$(grep -c '^inspect ' "${STUB_ROOT}/calls")"
known=0
while read -r lasts found; do
	known=$((known + lasts))
	answer="${found}"
	[ "${looks}" -gt "${known}" ] || break
done <"${STUB_ROOT}/states"
case "${answer}" in
gone)
	echo "Error response from daemon: No such container: database" >&2
	exit 1
	;;
silent)
	echo "Cannot connect to the Docker daemon: connect: no such file or directory" >&2
	exit 1
	;;
esac
case "$*" in
*RestartCount*) echo "${answer}" ;;
*) echo "${answer}" | cut -d ' ' -f 2 ;;
esac
