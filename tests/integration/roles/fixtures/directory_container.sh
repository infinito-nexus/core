#!/bin/sh
set -eu
variable="$(cat "$STUB_ROOT/variable")"
case " $* " in
*" -e $variable "*) ;;
*) exit 64 ;;
esac
cat >/dev/null
cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\0' ' ' >"$STUB_ROOT/processes"
printenv "$variable" >>"$STUB_ROOT/received.jsonl"
printf 'skipped person-of-call-%s: the email differs\n' "$(wc -l <"$STUB_ROOT/received.jsonl" | tr -d ' ')"
cat "$STUB_ROOT/verdict"
