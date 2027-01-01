#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-gitea/tests/integration/python/test_pod_start.py
# Args:
#   $1 overlay -- folder whose files Gitea finds in its custom folder, may be missing
#   $2 setup   -- program of the image that prepares the data folder and app.ini
# Environment:
#   GITEA_CUSTOM -- the custom folder of Gitea, set by the image
set -euo pipefail

overlay="${1:?folder of the overlay is required}"
setup="${2:?setup program of the image is required}"

mkdir -p "$GITEA_CUSTOM/conf" "$GITEA_CUSTOM/public" "$GITEA_CUSTOM/templates"
while IFS= read -r link; do
	case "$(readlink "$link")" in
	"$overlay"/*) rm "$link" ;;
	esac
done < <(find "$GITEA_CUSTOM/public" "$GITEA_CUSTOM/templates" -type l)
if [ -d "$overlay" ]; then
	while IFS= read -r file; do
		link="$GITEA_CUSTOM/${file#"$overlay"/}"
		mkdir -p "${link%/*}"
		ln -sf "$file" "$link"
	done < <(find "$overlay" -type f)
fi

settings="$GITEA_CUSTOM/conf/app.ini"
bash "$setup" || [ -s "$settings" ]
environment-to-ini --config "$settings"

exec gitea web
