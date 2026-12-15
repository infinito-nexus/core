#!/bin/sh
mode=""
alias=""
file=""
store=""
while [ $# -gt 0 ]; do
  case "$1" in
    -importcert|-list) mode="$1" ;;
    -alias) alias="$2"; shift ;;
    -file) file="$2"; shift ;;
    -keystore) store="$2"; shift ;;
  esac
  shift
done
case "$mode" in
  -importcert) printf '%s %s\n' "$alias" "$(cat "$file")" >> "$store" ;;
  -list) grep -q "^$alias " "$store" ;;
  *) exit 2 ;;
esac
