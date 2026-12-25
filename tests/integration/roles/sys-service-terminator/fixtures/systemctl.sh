#!/bin/sh
log="$FAKE_SYSTEMCTL_LOG"
state="$FAKE_SYSTEMCTL_STATE/${FAKE_HOST:-node}"
mkdir -p "$state"
[ "$1" = "--no-pager" ] && shift
command="$1"
eval "unit=\${$#}"
unit=$(printf '%s' "$unit" | tr -d "'")
tag="$unit${FAKE_HOST:+@$FAKE_HOST}"
case "$command" in
cat)
  [ "$unit" != "$FAKE_SYSTEMCTL_MISSING" ]
  ;;
show)
  load=loaded
  active=inactive
  result=success
  [ -f "$state/$unit.load" ] && load=$(cat "$state/$unit.load")
  [ -f "$state/$unit.active" ] && active=$(cat "$state/$unit.active")
  [ -f "$state/$unit.result" ] && result=$(cat "$state/$unit.result")
  printf 'Id=%s\nNames=%s\nLoadState=%s\nActiveState=%s\n' "$unit" "$unit" "$load" "$active"
  printf 'Result=%s\nSubState=dead\nUnitFileState=static\n' "$result"
  ;;
start|restart)
  printf 'start %s\n' "$tag" >> "$log"
  if [ -n "$FAKE_HOST" ] && [ "$FAKE_HOST" = "$FAKE_SYSTEMCTL_REFUSE_HOST" ]; then
    printf 'refused %s\n' "$tag" >> "$log"
    echo failed > "$state/$unit.active"
    echo exit-code > "$state/$unit.result"
    exit 1
  fi
  if [ "$unit" = "$FAKE_SYSTEMCTL_EXEC" ]; then
    printf 'probe %s\n' "$tag" >> "$log"
    echo active > "$state/$unit.active"
    [ -n "$FAKE_SYSTEMCTL_GONE" ] && echo not-found > "$state/$unit.load"
    (
      waited=0
      while [ "$waited" -lt 600 ] && ! grep -qx "$FAKE_SYSTEMCTL_RELEASE" "$log"; do
        sleep 0.2
        waited=$((waited + 1))
      done
      sleep "$FAKE_SYSTEMCTL_RUN_SECONDS"
      printf 'done %s\n' "$tag" >> "$log"
      if [ "$unit" = "$FAKE_SYSTEMCTL_FAIL" ]; then
        echo exit-code > "$state/$unit.result"
        echo failed > "$state/$unit.active"
      else
        echo inactive > "$state/$unit.active"
      fi
    ) </dev/null >/dev/null 2>&1 &
    exit 0
  fi
  printf 'done %s\n' "$tag" >> "$log"
  [ "$unit" != "$FAKE_SYSTEMCTL_FAIL" ]
  ;;
esac
