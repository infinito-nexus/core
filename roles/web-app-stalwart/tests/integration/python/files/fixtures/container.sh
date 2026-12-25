#!/bin/sh
containers="$STUB_ROOT/containers"
volumes="$STUB_ROOT/volumes"
echo "$1 $2" >>"$STUB_ROOT/calls"
case "$1 $2" in
"container ls")
	name="${5#name=^}"
	name="${name%\$}"
	[ ! -d "$containers/$name" ] || echo "$name"
	;;
"inspect --type")
	[ "$3" = "container" ] || exit 1
	case "$5" in
	*.Mounts*) cat "$containers/$6/mounts" ;;
	*.State.Running*) cat "$containers/$6/running" ;;
	*) exit 1 ;;
	esac
	;;
"container diff")
	cd "$containers/$3/layer" || exit 1
	find . -type f | sed 's|^\.|A |'
	;;
"container stop")
	[ -d "$containers/$3" ] || exit 1
	echo false >"$containers/$3/running"
	echo "$3"
	;;
"container start")
	[ -d "$containers/$3" ] || exit 1
	echo true >"$containers/$3/running"
	echo "$3"
	;;
"container cp")
	[ ! -e "$STUB_ROOT/copy-fails" ] || exit 1
	[ ! -e "$STUB_ROOT/copy-is-empty" ] || exit 0
	cp -a "$containers/${4%%:*}/layer${4#*:}" "$5"
	;;
"volume ls")
	name="${5#name=^}"
	name="${name%\$}"
	[ ! -d "$volumes/$name" ] || echo "$name"
	;;
"volume inspect")
	[ -d "$volumes/$5" ] || exit 1
	echo "$volumes/$5"
	;;
"volume create")
	mkdir "$volumes/$7"
	echo "$7"
	;;
*) exit 1 ;;
esac
