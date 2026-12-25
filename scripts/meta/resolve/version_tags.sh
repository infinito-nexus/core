#!/usr/bin/env bash
#
# Output:
#   The version tags that may be released, one per line, the highest last.
#
# Env:
#   REPOSITORY_DIR          checkout to read; empty reads the current directory
#   WITHDRAWN_RELEASE_TAGS  space-separated tags whose images were taken back
set -euo pipefail

REPOSITORY_DIR="${REPOSITORY_DIR:-.}"

git -C "${REPOSITORY_DIR}" tag -l 'v*' | sort -V |
	awk 'index(" " ENVIRON["WITHDRAWN_RELEASE_TAGS"] " ", " " $0 " ") == 0'
