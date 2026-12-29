#!/usr/bin/env bash
# Param: INFINITO_WHITELIST - roles of the regular line ('' = every role)
# Param: INPUT_PRIORITY - priority line of the run
# Param: INPUT_MODE - deploy modes the run draws from
# Param: INPUT_NETWORK - network axis of the run
# Param: INPUT_VPN - WireGuard mesh axis of the run
# Param: INPUT_MIGRATION - migration axis of the run
# Param: INPUT_DISTROS - distro pool of the run ('' = every declared distro)
# Param: INPUT_FILESYSTEM - filesystem pool of the run ('' = every declared kind)
# Param: INPUT_ARCHITECTURES - architecture pool of the run ('' = amd64 and arm64)
# Param: INPUT_LIFECYCLES - lifecycle envelope of the run
# Param: INPUT_RESUME - lowest batch index the run deploys
# Param: INPUT_QUEUE_ROWS - 'true' lets rows wait for a runner inside the queue window
# Param: INFINITO_CI_SWEEP - sweep number driving the axis rotations
# Param: INFINITO_CI_CHUNK_SIZE - rows one batch holds ('' or 0 = derived)
set -euo pipefail

# shellcheck source=scripts/meta/env/load.sh
source scripts/meta/env/load.sh

batches="$(
	"${PYTHON}" -m cli.meta.ci.matrix --beside "${INPUT_RESUME}" \
		--queue-rows "${INPUT_QUEUE_ROWS}" \
		--sweep "${INFINITO_CI_SWEEP}" \
		--whitelist "${INFINITO_WHITELIST}" \
		--priority "${INPUT_PRIORITY}" \
		--modes "${INPUT_MODE}" \
		--network "${INPUT_NETWORK}" \
		--vpn "${INPUT_VPN}" \
		--migration "${INPUT_MIGRATION}" \
		--distros "${INPUT_DISTROS}" \
		--filesystem "${INPUT_FILESYSTEM}" \
		--architectures "${INPUT_ARCHITECTURES}" \
		--lifecycles "${INPUT_LIFECYCLES}"
)"

mask_free_batches="$("${PYTHON}" -m cli.meta.ci.custom_roles escape <<<"${batches}")"
echo "batches=${mask_free_batches}" >>"${GITHUB_OUTPUT}"
echo "batches=${batches}"
