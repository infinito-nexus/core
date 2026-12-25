#!/bin/bash
# Param: $STUB_LOG  file every call is appended to, with the name the stub was called by
{ printf '%s' "${0##*/}" && printf ' <%s>' "$@" && echo; } >>"$STUB_LOG"
