#!/usr/bin/env bash
# Env:
#   BEFORE             commit main stood at before the push (required)
#   INFINITO_DISTROS   distributions main needs an image of (required)
#   GH_TOKEN           token that may read actions, contents and pull requests
#   GITHUB_REPOSITORY  owner and name of the repository
#   GITHUB_SHA         commit main moved to
#   GITHUB_OUTPUT      file `run`, `pull` and `images` are appended to, or `reason` alone
set -euo pipefail

resolve="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../meta/resolve/repository" && pwd)"
read -r -a distros <<<"${INFINITO_DISTROS:?Missing INFINITO_DISTROS}"
owner="$("${resolve}/owner.sh")"
name="$("${resolve}/name.sh")"

python3 -m cli.meta.ci.tested_tree \
	--repository "${GITHUB_REPOSITORY:?Missing GITHUB_REPOSITORY}" \
	--before "${BEFORE:?Missing BEFORE}" \
	--commit "${GITHUB_SHA:?Missing GITHUB_SHA}" \
	--images "ghcr.io/${owner}/${name}" \
	--distros "${distros[@]}"
