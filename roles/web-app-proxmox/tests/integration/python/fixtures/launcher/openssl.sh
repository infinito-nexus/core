#!/bin/sh
[ -r "$6" ] || exit 1; printf 'sha256 Fingerprint=%s\n' "$(sha256sum <"$6" | cut -c1-64 | tr a-f A-F | sed 's/../&:/g; s/:$//')"
