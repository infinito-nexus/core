#!/bin/sh
# Param: $0             link named like the program it stands in for
# Param: $STUB_LOG       file the name of every called program is appended to
# Param: $STUB_FAILURES  "<program>=<number of its first calls that fail>", space-separated
# Param: $STUB_UNIT      unit file the playbook installs
name=${0##*/}
echo "$name" >>"$STUB_LOG"
[ "$name" != ansible-galaxy ] || mkdir -p roles/galaxy
failures=$(printf '%s\n' "$STUB_FAILURES" | tr ' ' '\n' | sed -n "s/^$name=//p")
[ -z "$failures" ] || [ "$(grep -cx "$name" "$STUB_LOG")" -gt "$failures" ] || exit 1
case "$name" in
ansible-galaxy) exec cp requirements.yml roles/galaxy/installed ;;
ansible-playbook) : >"$STUB_UNIT" ;;
esac
