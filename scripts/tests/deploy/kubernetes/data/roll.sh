#!/usr/bin/env bash
# Param:
#   $1    the program that reaches the cluster
#   $2    namespace of the engine
#   $3    its StatefulSet
#   $4    seconds the change may take
set -euo pipefail

"$1" rollout restart "statefulset/$3" --namespace "$2"
"$1" rollout status "statefulset/$3" --namespace "$2" --timeout "$4s"
