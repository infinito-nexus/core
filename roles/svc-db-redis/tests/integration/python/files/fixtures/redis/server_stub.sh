#!/bin/sh
# Param: FAKE_DIR - gets the arguments in argv; when it holds answers/.INFO, the server runs until its marks are gone or the wrapper has waited three rounds
printf '%s\n' "$@" > "$FAKE_DIR/argv"
[ -f "$FAKE_DIR/answers/.INFO" ] || exit 0
while [ -n "$(find "$FAKE_DIR" -maxdepth 1 -name ".infinito-ha-*")" ] &&
  [ "$(cat "$FAKE_DIR/rounds" 2>/dev/null | wc -l)" -lt 3 ]; do
  command -p sleep 0.1
done
