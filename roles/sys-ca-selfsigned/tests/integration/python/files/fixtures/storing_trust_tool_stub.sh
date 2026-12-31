#!/usr/bin/env sh
set -eu

cat "$CA_TRUST_CERT" >>"$PUBLIC_BUNDLE"
