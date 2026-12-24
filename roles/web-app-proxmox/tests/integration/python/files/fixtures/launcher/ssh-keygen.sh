#!/bin/sh
# Param -f: file that receives the private key, beside it NAME.pub with the same number.
set -eu
while [ "$1" != -f ]; do
	shift
done
[ ! -e "$2" ]
echo "private $$" >"$2"
echo "ssh-ed25519 public-$$ comment" >"$2.pub"
