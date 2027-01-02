#!/usr/bin/env bash
# Argv: <directory> <distro>-<architecture>
#   directory  the downloaded marks; it does not exist while nothing is red
#   image      the image this installation deploys
set -euo pipefail

directory="${1:?Usage: refuse.sh <directory> <distro>-<architecture>}"
image="${2:?Usage: refuse.sh <directory> <distro>-<architecture>}"

reasons=()
shopt -s nullglob
for path in "${directory}"/*; do
	mark="${path##*/}"
	[[ "${mark}" == image-* && "${mark}" != "image-${image}" ]] || reasons+=("${mark}")
done

if ((${#reasons[@]} > 0)); then
	echo "::error title=Installation not started::This run is already red: ${reasons[*]}. Nothing was deployed."
	exit 1
fi
echo "✅ Nothing ends the installation of ${image}."
