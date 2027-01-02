#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
shift
while [ "$#" -gt 0 ]; do
  case "$1" in
    -e)
      case "$2" in *=*) export "${2?}" ;; esac
      shift 2
      ;;
    -u|-w|--user|--workdir) shift 2 ;;
    -*) shift ;;
    *) shift; break ;;
  esac
done
exec "$@"
