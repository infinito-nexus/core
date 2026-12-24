#!/bin/sh
# Param: $STUB_LOG       file every call is appended to
# Param: $STUB_EXISTING  name of the one container that exists
# Param: $STUB_STOP_RC   exit code of `container stop`
case "$1" in
inspect)
	echo inspect >>"$STUB_LOG"
	[ "$4" = "$STUB_EXISTING" ]
	;;
stop)
	mounted=gone
	[ ! -d "$SSO_PROXY_CFG_PATH" ] || mounted=there
	echo "stop $2, directory $mounted" >>"$STUB_LOG"
	exit "$STUB_STOP_RC"
	;;
*) exit 2 ;;
esac
