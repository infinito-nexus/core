#!/bin/sh
printf '  HTTP/1.1 301 Moved Permanently\n  HTTP/1.1 %s Stub\n' "${STUB_CODE}" >&2
exit "${STUB_RC}"
