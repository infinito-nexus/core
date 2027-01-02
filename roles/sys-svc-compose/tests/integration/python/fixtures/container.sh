#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_CONTAINER_LOG"
case "$3" in
--quiet)
  if grep -qxF -- "${5#label=}" "$FAKE_CONTAINER_LEFTOVERS"; then
    echo 0123456789ab
  fi
  ;;
--filter)
  name=$(printf '%s' "$4" | sed -e 's/^name=^\/?//' -e 's/\$$//')
  grep -E "^$name " "$FAKE_CONTAINER_NAMESAKES"
  ;;
esac
exit 0
