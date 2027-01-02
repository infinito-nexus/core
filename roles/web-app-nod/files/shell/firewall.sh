#!/bin/sh
# Param: NOD_HOST_ADDRESSES - public IPv4 addresses of the host, comma-separated, which upstream's script leaves open
# Param: XTABLES_LOCKFILE - lock file of iptables; the default lies on the read-only root
set -eu
iptables-restore --wait 10 <<RULES
*mangle
:OUTPUT ACCEPT [0:0]
-A OUTPUT ! -o lo -d ${NOD_HOST_ADDRESSES:?} -j DROP
COMMIT
RULES
exec /usr/local/bin/nod-workspace-network
