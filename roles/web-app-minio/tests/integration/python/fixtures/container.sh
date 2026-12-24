#!/usr/bin/env bash
printf '%s\n' "$*" >> "${STUB_LOG}/container"
[ "$1" = "exec" ] || exit 1
shift
passed=()
interactive=0
while [[ "$1" == -* ]]; do
	case "$1" in
	-i)
		interactive=1
		shift
		;;
	-e)
		passed+=("$2=${!2}")
		shift 2
		;;
	*) exit 1 ;;
	esac
done
[ "$1" = "${STUB_CID}" ] || exit 1
shift
((interactive)) || exec </dev/null
exec env -i \
	PATH="${STUB_IMAGE_TOOLS}" \
	STUB_HOST_PATH="${PATH}" \
	TMPDIR="${STUB_IMAGE_TMP}" \
	STUB_LOG="${STUB_LOG}" \
	STUB_ACCESS="${STUB_ACCESS}" \
	STUB_ACCOUNT_RC="${STUB_ACCOUNT_RC}" \
	MINIO_ROOT_USER="${STUB_ROOT_USER}" \
	MINIO_ROOT_PASSWORD="${STUB_ROOT_PASSWORD}" \
	"${passed[@]}" "$@"
