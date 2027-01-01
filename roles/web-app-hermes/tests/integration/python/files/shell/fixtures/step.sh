#!/bin/sh
# Env: RAN - file it writes its name into
# Env: PREPARE_ENDS, WEBUI_ENDS, MAIN_ENDS - status this step ends with, "stays" for one that waits
# Env: MAIN_FOLLOWS - step that has to run before the main one goes on, empty for none
set -u
name=$(basename "$0")
echo "$name${1:+ $*}" >>"$RAN"
case "$name" in
prepare) ends=$PREPARE_ENDS ;;
webui) ends=$WEBUI_ENDS ;;
*)
	ends=$MAIN_ENDS
	until [ -z "$MAIN_FOLLOWS" ] || grep -qx "$MAIN_FOLLOWS" "$RAN"; do sleep 0.1; done
	;;
esac
[ "$ends" = stays ] || exit "$ends"
stopped() {
	echo "$name stopped" >>"$RAN"
	exit 0
}
trap stopped TERM
echo "$name waits"
sleep 30 >/dev/null 2>&1 &
wait $!
