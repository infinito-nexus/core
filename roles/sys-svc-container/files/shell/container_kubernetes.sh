#!/bin/sh
# shellcheck disable=SC2016

_die() { echo "[container] $1" >&2; exit 126; }
while :; do
  IFS= read -r _line || _die "the input ended before the variables did"
  : "${_line:?arrived empty on stdin}"
  [ "$_line" != "--" ] || break
  _line=$(printf '%b.' "$_line")
  export "${_line%.}"
done
_user=$1 _folder=$2 _where=$3
shift 3
[ -z "$_folder" ] || cd "$_folder" || exit 126
[ -n "$_user" ] || exec "$@"
_name=${_user%%:*}
_wanted=$(id -u "$_name" 2>/dev/null) || _wanted=$_name
_own=$(id -u)
[ "$_own" != "$_wanted" ] || exec "$@"
if [ "$_own" = 0 ] && _name=$(id -nu "$_name" 2>/dev/null); then
  exec su -s /bin/sh -c 'exec "$0" "$@"' -- "$_name" "$@"
fi
_die "$_where runs as user $_own and cannot switch to $_user; let the role run its container as that user"
