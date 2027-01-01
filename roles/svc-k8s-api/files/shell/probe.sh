#!/bin/sh
# Param: 1 - the function a test pod runs; what follows are its arguments
# Env: ATTEMPTS OPEN_PORT CLOSED_PORT UNASKED_PORT UNREACHED NOT_CLOSED
set -u

reach() {
	nc -z -w 2 "$1" "$2"
}

find_name() {
	nslookup -timeout=1 -retry=1 "$1" "$2" >/dev/null 2>&1
}

listen() {
	httpd -p "$OPEN_PORT" -h /home
	httpd -p "$UNASKED_PORT" -h /home
	exec httpd -f -p "$CLOSED_PORT" -h /home
}

# Param: 1 - address of the pod that listens
reached() {
	i=0
	while [ "$i" -lt "$ATTEMPTS" ]; do
		reach "$1" "$CLOSED_PORT" && reach "$1" "$UNASKED_PORT" && exit 0
		i=$((i + 1))
		sleep 1
	done
	exit "$UNREACHED"
}

# Param: 1 - address of the pod that listens
closed() {
	i=0
	n=0
	while [ "$i" -lt "$ATTEMPTS" ]; do
		if reach "$1" "$OPEN_PORT" && ! reach "$1" "$CLOSED_PORT" && ! reach "$1" "$UNASKED_PORT"; then
			n=$((n + 1))
		else
			n=0
		fi
		[ "$n" -ge 3 ] && exit 0
		i=$((i + 1))
		sleep 1
	done
	exit 1
}

# Param: 1 - name of a Service
# Param: 2 - address that is asked for it
found() {
	i=0
	while [ "$i" -lt "$ATTEMPTS" ]; do
		find_name "$1" "$2" && exit 0
		i=$((i + 1))
		sleep 1
	done
	grep -E '^(nameserver|search) ' /etc/resolv.conf >/dev/termination-log
	exit "$UNREACHED"
}

# Param: 1 - name of a Service
# Param: 2 - address that is asked for it
# Param: 3 - address of the pod that listens
still_found() {
	i=0
	n=0
	code=$NOT_CLOSED
	while [ "$i" -lt "$ATTEMPTS" ]; do
		if reach "$3" "$UNASKED_PORT"; then
			n=0
			code=$NOT_CLOSED
		elif find_name "$1" "$2"; then
			n=$((n + 1))
		else
			n=0
			code=$UNREACHED
		fi
		[ "$n" -ge 3 ] && exit 0
		i=$((i + 1))
		sleep 1
	done
	exit "$code"
}

"$@"
