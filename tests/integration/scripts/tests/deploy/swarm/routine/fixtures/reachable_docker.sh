#!/usr/bin/env bash
[ "$1" = exec ] || exit 64
shift 2
asked="$*"
case "${asked}" in
*"{{ .PublishedPort }}/{{ .Protocol }}"*) printf '%s\n' "${STUB_PORTS}" ;;
*".Spec.Mode.Replicated.Replicas"*) echo 1 ;;
"timeout 5 bash -c </dev/tcp/127.0.0.1/"*) grep -qxF "${asked##*/}" <<<"${STUB_OPEN}" ;;
*) exit 64 ;;
esac
