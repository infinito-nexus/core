#!/usr/bin/env bash
# Argv: <directory> <mark> [<mark> ...]
#   directory  where the marks land; the caller uploads it as an artifact
#   mark       image-<distro>-<architecture> ends the installations of that
#              image, any other name ends every installation
set -euo pipefail

directory="${1:?Usage: mark.sh <directory> <mark> [<mark> ...]}"
shift
: "${1:?Usage: mark.sh <directory> <mark> [<mark> ...]}"

mkdir -p "${directory}"
touch "${@/#/"${directory}/"}"
echo "🛑 Installations of this run that have not started end now: $*"
