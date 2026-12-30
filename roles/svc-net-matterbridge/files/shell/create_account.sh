#!/bin/sh
# Param $1: path of mmctl inside the Mattermost container.
# Param $2: name of the account.
# Param $3: mail address of the account.
# Param stdin: password of the account, one line.
set -eu
IFS= read -r password
: "${password:?arrived empty on stdin}"
exec "$1" --local user create \
  --username "$2" \
  --email "$3" \
  --password "$password" \
  --email-verified \
  --disable-welcome-email
