#!/usr/bin/env bash
#
# Inputs via env:
#   EVENT_ACTION  what happened to the pull request, e.g. labeled or synchronize.
#   EVENT_LABEL   the label a labeled event set, empty for every other event.
#   PR_NUMBER     the pull request number, named in the answer.
#   HEAD_SHA      the commit the answer is about.

set -euo pipefail

: "${EVENT_ACTION:?}"
: "${PR_NUMBER:?}"
: "${HEAD_SHA:?}"

if [[ "${EVENT_ACTION}" != "labeled" || "${EVENT_LABEL}" != "🛡️ Trusted" ]]; then
	echo "Commit ${HEAD_SHA} of fork PR #${PR_NUMBER} is not released. The privileged image build and mirror run fork content with a packages:write token, so they start only when a maintainer applies the '🛡️ Trusted' label after reading that commit. When the PR still carries the label from an earlier commit, remove it and apply it again." >&2
	exit 1
fi
echo "A maintainer released commit ${HEAD_SHA} of fork PR #${PR_NUMBER}; the privileged image build and mirror may run."
