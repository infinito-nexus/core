# shellcheck shell=bash
# Args:
#   $1  a port of this container
# Input:
#   one HTTP request that asks to close the connection behind the answer
# Output:
#   the answer as the server on the port sends it

exec 3<>"/dev/tcp/127.0.0.1/$1" || exit 1
cat >&3
exec cat <&3
