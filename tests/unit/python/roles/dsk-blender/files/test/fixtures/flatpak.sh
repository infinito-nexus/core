#!/usr/bin/env bash
# Param: FLATPAK_PROBE the file receiving the working directory, HOME and argv.
# Param: FLATPAK_STDERR the line printed to stderr; FLATPAK_RC the exit status.
printf "%s\n" "$PWD" "$HOME" "$@" > "$FLATPAK_PROBE"
echo "$FLATPAK_STDERR" >&2
exit "$FLATPAK_RC"
