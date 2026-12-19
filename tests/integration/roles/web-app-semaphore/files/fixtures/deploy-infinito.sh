#!/usr/bin/env bash
printf '%s\n' "$@" > "$FAKE_INFINITO_ARGS"
previous=""
for arg in "$@"; do
  if [ "$previous" = --password-file ]; then
    cat "$arg" > "$FAKE_INFINITO_PASSWORD"
  fi
  previous="$arg"
done
