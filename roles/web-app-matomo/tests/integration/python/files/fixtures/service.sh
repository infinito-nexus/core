#!/bin/sh
# Param: $STUB_DIR  holds `former.log` (tasks before this run), `run.log` (this run) and the log `calls`
echo "$1 $2" >>"$STUB_DIR/calls"
[ "$2" = logs ] || exit 0
case " $* " in
*" --since "*) ;;
*) cat "$STUB_DIR/former.log" ;;
esac
cat "$STUB_DIR/run.log"
