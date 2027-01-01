#!/bin/sh
set -eu
folder="$(dirname "$(readlink -f "$0")")"
export KUBECONFIG="${folder}/access.yaml"
exec "${folder}/kubectl" "$@"
