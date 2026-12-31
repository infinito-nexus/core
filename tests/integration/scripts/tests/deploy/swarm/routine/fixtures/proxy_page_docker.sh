#!/usr/bin/env bash
printf '%s\n' "$*" >>"${STUB_LOG}"
[ "$1" = exec ] || exit 64
shift
[ "$1" = -i ] && shift
node="$1"
shift
wiki="${NEW_NODE}: docker exec -i -u www-data ${STUB_CONTAINER} php maintenance/run.php"
tasks="${MGR}: docker service ps --filter node=${INITIAL_NODE} --format {{.CurrentState}}"
case "${node}: $*" in
"${tasks} mediawiki_mediawiki") printf '%s\n' "${STUB_LEFT?}" ;;
"${MGR}: docker service ls --format {{.Name}}") printf '%s\n' "${STUB_SERVICES?}" ;;
"${MGR}: docker service ls "*) echo "mediawiki_mediawiki ${STUB_REPLICAS}" ;;
"${NEW_NODE}: docker ps "*) echo "${STUB_CONTAINER}" ;;
"${wiki} edit Swarm_drill") tee "${STUB_LOG}.text" >>"${STUB_LOG}" ;;
"${wiki} eval")
	cat >/dev/null
	printf '%s\n' "${STUB_READER}"
	;;
"${MGR}: curl "*)
	grep -qx 'Cookie: wikiUserID=7; wikiToken=stub' || exit 22
	[ "${STUB_PROXY}" = ok ] || exit 22
	page="${STUB_PAGE}"
	[ "$(grep -c ' curl ' "${STUB_LOG}")" -lt "${STUB_REPLICAS#*/}" ] || page="${STUB_LAST_PAGE}"
	printf '%s\n' "${page//@TEXT@/$(cat "${STUB_LOG}.text")}"
	;;
*) exit 64 ;;
esac
