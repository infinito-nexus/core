#!/usr/bin/env bash
# Param GH_RUNS, GH_VERSIONS: files with the answer for the active runs and for the versions of an image.
# Param GH_DELETED: file that takes the id of every deleted version.
set -euo pipefail

url="$(printf '%s\n' "$@" | grep '^/')"
case "${url}" in
*'/actions/runs?status=in_progress'*) cat "${GH_RUNS:?}" ;;
*'/actions/runs?'*) printf '{"workflow_runs":[]}\n' ;;
*/versions/*) printf '%s\n' "${url##*/}" >>"${GH_DELETED:?}" ;;
*'/versions?'*) cat "${GH_VERSIONS:?}" ;;
*) exit 1 ;;
esac
