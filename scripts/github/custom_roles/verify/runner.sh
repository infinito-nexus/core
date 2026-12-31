#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
cd "${REPO_ROOT}"

./scripts/github/runner/mount_spare_disk.sh /mnt 75
./scripts/github/runner/relocate_docker_dataroot.sh 75
./scripts/github/runner/enlarge_swap.sh
./scripts/github/runner/raise_sysctl_floors.sh roles/svc-runner/vars/main.yml
./scripts/github/runner/reserve_compose_ports.sh ./compose.yml
