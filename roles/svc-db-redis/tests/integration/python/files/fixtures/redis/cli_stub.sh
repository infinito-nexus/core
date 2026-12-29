#!/bin/sh
# Param: FAKE_DIR           - holds the replies: answers/<host> to get-master-addr-by-name, answers/<host>.MASTER and answers/<host>.PING to these commands, answers/.INFO and answers/.CONFIG of this instance itself
# Param: STUB_EXPECTED_AUTH - password a Sentinel expects
# Param: REDIS_PASSWORD     - password this instance expects
command=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h) host="$2"; shift 2 ;;
    MASTER | PING | INFO | CONFIG) command=".$1"; shift ;;
    *) shift ;;
  esac
done
case "$command" in
  .PING) ;;
  .INFO | .CONFIG) [ "$REDISCLI_AUTH" = "$REDIS_PASSWORD" ] || exit 1 ;;
  *) [ "$REDISCLI_AUTH" = "$STUB_EXPECTED_AUTH" ] || exit 1 ;;
esac
[ -f "$FAKE_DIR/answers/$host$command" ] || exit 1
cat "$FAKE_DIR/answers/$host$command"
