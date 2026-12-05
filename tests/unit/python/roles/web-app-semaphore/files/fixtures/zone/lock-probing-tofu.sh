#!/bin/sh
bin="${0%/*}"
"${bin}/python3" -c '
import fcntl, sys
for path in open(sys.argv[1]).read().splitlines():
    with open(path, "a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            print("free", path, file=sys.stderr)
        except BlockingIOError:
            print("held", path, file=sys.stderr)
' "${bin}/probed-locks"
exec "${bin}/tofu-real" "$@"
