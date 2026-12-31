#!/bin/sh
set -e
case " $* " in
*" -x"* | *" --extract "*) ;;
*) exec env PATH="$IMAGE_PATH" tar "$@" ;;
esac
unpacked=$(PATH=$IMAGE_PATH tar -v "$@")
if printf '%s\n' "$unpacked" | grep -qx './'; then
	echo "tar: .: Cannot change mode to rwxrwxrwx: Operation not permitted" >&2
	exit 2
fi
