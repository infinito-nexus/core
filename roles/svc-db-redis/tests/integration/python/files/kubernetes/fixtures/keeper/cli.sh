#!/bin/sh
# Param: ANSWERS - folder with the state of each instance and the list of all questions
set -eu
address="$2"
read -r _login
question=$(cat)
printf '%s\n' "$address $question" >>"${ANSWERS:?}/asked"
echo OK
case "$question" in
  INFO*) cat "$ANSWERS/$address.info" ;;
  "SENTINEL MASTER"*) cat "$ANSWERS/$address.sentinel" ;;
  *) echo OK ;;
esac
