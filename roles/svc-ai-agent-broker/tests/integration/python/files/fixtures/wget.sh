#!/bin/sh
# Env: ANSWERS_AT - the call from which on it answers
# Env: TRIES - file it counts its calls in
echo x >>"$TRIES"
for address; do :; done
echo "$address"
[ "$(wc -l <"$TRIES")" -ge "$ANSWERS_AT" ]
