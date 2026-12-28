#!/bin/sh
call="${BAO_TOKEN:-}|$*"
printf '%s\n' "$call" >>"$BAO_FAKE_CALLS"
if [ -n "${BAO_FAKE_FAIL:-}" ]; then
  case "$call" in
    "$BAO_FAKE_FAIL"*) echo "Error making API request. Code: 500." >&2; exit 2 ;;
  esac
fi
case "$*" in
  *"-format=json -f auth/approle/role/store/secret-id"*)
    printf '{\n  "data": {\n    "secret_id": "sid-1",\n    "secret_id_accessor": "acc-1"\n  }\n}\n' ;;
  *"auth/approle/role/store/role-id"*) printf 'rid-1' ;;
  *"auth/approle/login"*)
    cat >"$BAO_FAKE_STDIN"
    printf '{\n  "auth": {\n    "client_token": "store-token",\n    "accessor": "tok-acc-1"\n  }\n}\n' ;;
esac
