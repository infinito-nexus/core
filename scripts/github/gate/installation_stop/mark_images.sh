#!/usr/bin/env bash
# Argv: <directory>, as mark.sh takes it
#
# Env:
#   INFINITO_DISTROS  the distributions the build had to deliver
#   IMAGE_ARCH        the architecture it built
#   IMAGE_DIGEST_DIR  holds <distro>.<architecture> for every delivered image
set -euo pipefail

directory="${1:?Usage: mark_images.sh <directory>}"
: "${INFINITO_DISTROS:?Missing INFINITO_DISTROS}"
: "${IMAGE_ARCH:?Missing IMAGE_ARCH}"
: "${IMAGE_DIGEST_DIR:?Missing IMAGE_DIGEST_DIR}"

marks=()
for distro in ${INFINITO_DISTROS}; do
	[[ -s "${IMAGE_DIGEST_DIR}/${distro}.${IMAGE_ARCH}" ]] || marks+=("image-${distro}-${IMAGE_ARCH}")
done

if ((${#marks[@]} == 0)); then
	echo "Every ${IMAGE_ARCH} image was delivered; no installation ends."
	exit 0
fi

bash "$(dirname "${BASH_SOURCE[0]}")/mark.sh" "${directory}" "${marks[@]}"
