#!/usr/bin/env bash
planted="DB_PASSWORD=${FAKE_PLANTED}"
case "$1 $2 $3" in
"service ps "*) echo "t1|demo_web.1 node=wrk-01 desired=Shutdown current=Failed error=exec: app ${planted}" ;;
"inspect --type task") echo "t1|exit=3 message=started" ;;
"ps -a "*)
	case "${FAKE_NODE}" in
	wrk-*) echo "cid-${FAKE_NODE}" ;;
	esac
	;;
"inspect --type container")
	case "$*" in
	*"failed health probe"*) ;;
	*state=*) echo "/demo_web.1.${FAKE_NODE} state=exited exit=3" ;;
	*) echo "cid-${FAKE_NODE} /demo_web ${FAKE_STATE}" ;;
	esac
	;;
esac
