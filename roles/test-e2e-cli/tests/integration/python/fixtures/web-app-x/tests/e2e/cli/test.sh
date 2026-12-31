#!/usr/bin/env bash
set -euo pipefail

: "${X_CONTAINER:?}"

container exec "${X_CONTAINER}" true
