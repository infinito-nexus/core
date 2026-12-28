#!/bin/sh
set -eu
printf 'systemctl %s\n' "$*" >>"$FAKE_LOG"
state="$FAKE_ROOT/state"
mkdir -p "$state"
for unit in "$@"; do :; done

run() {
	sed -n "s|^$1=-\{0,1\}/usr/sbin/||p" "$state/loaded" >"$state/commands"
	sh "$state/commands"
}

case "$*" in
daemon-reload) cp "$FAKE_ROOT"/etc/systemd/system/*.service "$state/loaded" ;;
"-q is-enabled $unit") [ -f "$state/enabled" ] ;;
"-q is-active $unit") [ -f "$state/active" ] ;;
"enable --now $unit")
	touch "$state/enabled"
	[ -f "$state/active" ] || run ExecStart
	touch "$state/active"
	;;
"stop $unit")
	if [ -f "$state/active" ] && ! run ExecStop; then
		echo "systemctl: ExecStop of $unit failed" >&2
	fi
	rm -f "$state/active"
	;;
*) exit 2 ;;
esac
