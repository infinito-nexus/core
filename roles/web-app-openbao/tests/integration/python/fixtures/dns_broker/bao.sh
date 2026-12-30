#!/bin/sh
printf '%s|%s\n' "${BAO_TOKEN:-}" "$*" >>"$BAO_FAKE_CALLS"
case "$*" in
  *"auth/approle/login"*)
    cat >/dev/null
    printf '{\n  "auth": {\n    "client_token": "broker-token",\n    "accessor": "broker-acc-1"\n  }\n}\n' ;;
esac
