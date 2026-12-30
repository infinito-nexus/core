#!/usr/bin/env bash
# shellcheck shell=bash

set -euo pipefail

exec python3 "$(dirname "${BASH_SOURCE[0]}")/vendor_hit.py"
