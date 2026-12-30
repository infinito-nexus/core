#!/bin/sh
# Param: $1              local.config.php to rewrite in place.
# Param: PATCH_HOSTNAME  database host:port, escaped for the / delimiter.
# Param: PATCH_DATABASE  database name, escaped for the / delimiter.
# Param: PATCH_USERNAME  database user, escaped for the / delimiter.
# Param: PATCH_PASSWORD  database password, escaped for the / delimiter.
# Param: PATCH_URL       system.url, escaped for the # delimiter.
# Param: PATCH_ADMIN_MAIL  config.admin_email, comma-separated and unescaped.
# Output: "PATCHED" when the content of $1 changed, nothing when it already matched.
set -eu

config="$1"
script="$(mktemp)"
trap 'rm -f "${script}"' EXIT

admin_mail="$(printf '%s' "${PATCH_ADMIN_MAIL}" | sed -e "s/['\\\\]/\\\\&/g" -e 's/[&#\\]/\\&/g')"

printf '%s\n' \
	"s/('hostname'\s*=>\s*')[^']*(',)/\1${PATCH_HOSTNAME}\2/" \
	"s/('database'\s*=>\s*')[^']*(',)/\1${PATCH_DATABASE}\2/" \
	"s/('username'\s*=>\s*')[^']*(',)/\1${PATCH_USERNAME}\2/" \
	"s/('password'\s*=>\s*')[^']*(',)/\1${PATCH_PASSWORD}\2/" \
	"s#('url'\s*=>\s*')[^']*(',)#\1${PATCH_URL}\2#" \
	"s#('admin_email'\s*=>\s*')(\\\\.|[^'\\\\])*(',)#\1${admin_mail}\3#" \
	>"${script}"

rewrite() {
	sed -E "$@" -f "${script}" "${config}"
}

[ "$(rewrite | cksum)" = "$(cksum <"${config}")" ] && exit 0
rewrite -i
echo PATCHED
