#!/usr/bin/env bash
case " $* " in *" utils.cleanup.nginx_vhosts "*) exit 1 ;; esac
exec "${STUB_PYTHON}" "$@"
