#!/usr/bin/env bash
printf '%s %s %s %s init=%s\n' "$(basename "$0")" "$PWD" "$INFINITO_CACHE_TLS_HOSTS" "$INFINITO_CACHE_UPSTREAMS" "${INFINITO_CACHE_PACKAGE_FRONTEND_INIT_IMAGE:-}" >>"$STUB_LOG"
