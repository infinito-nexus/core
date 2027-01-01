#!/usr/bin/env bash
# Param:
#   $1    the program that reaches the cluster
#   $2    namespace of the engine
#   $3    its Cluster
#   $4    seconds the change may take
set -euo pipefail

restarted="$(date --utc +%Y-%m-%dT%H:%M:%SZ)"
cluster="clusters.postgresql.cnpg.io/$3"

"$1" annotate "${cluster}" --namespace "$2" --overwrite "kubectl.kubernetes.io/restartedAt=${restarted}"
"$1" wait pods --namespace "$2" --selector "cnpg.io/cluster=$3,cnpg.io/podRole=instance" \
	--for "jsonpath={.metadata.annotations.kubectl\.kubernetes\.io/restartedAt}=${restarted}" --timeout "$4s"
"$1" wait "${cluster}" --namespace "$2" --for "jsonpath={.status.phase}=Cluster in healthy state" --timeout "$4s"
