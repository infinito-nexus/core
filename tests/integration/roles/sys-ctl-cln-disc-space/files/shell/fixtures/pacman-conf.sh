#!/bin/sh
printf "%s/\n%s/\n" "${STUB_UNWRITABLE:?}" "${STUB_WRITABLE:?}"
