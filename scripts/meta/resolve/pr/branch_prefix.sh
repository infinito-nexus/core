#!/usr/bin/env bash
set -euo pipefail

: "${PR_HEAD_REF:?Missing PR_HEAD_REF}"
: "${PR_SCOPE:?Missing PR_SCOPE}"

exec python3 -m cli.contributing.pull_request.branch scope \
	--ref="${PR_HEAD_REF}" --scope="${PR_SCOPE}"
