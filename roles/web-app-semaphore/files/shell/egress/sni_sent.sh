#!/bin/sh
# Param: stdin - one line per Squid external ACL lookup: the %ssl::>sni of the tunnel's client hello, "-" without a server name, then the ACL arguments Squid adds, "-" for none
# Param: stdout - OK when the client hello named a server, ERR otherwise
while read -r sni _; do
  case "$sni" in
    "" | -) echo ERR ;;
    *) echo OK ;;
  esac
done
