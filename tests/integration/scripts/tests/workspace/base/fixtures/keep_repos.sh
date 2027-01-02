#!/usr/bin/env bash
# Param REPOS, SEEN: folder of the repo files, and the folder that gets the state a package install meets.
set -euo pipefail

cp -R "${REPOS:?}" "${SEEN:?}"
