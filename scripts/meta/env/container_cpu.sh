#!/usr/bin/env bash
# Param container_cpu_env_flags <array name>: appends one `-e KEY=VALUE` pair to
#   the named array per worker variable the caller set (INFINITO_WORKER_CPU,
#   OMP_NUM_THREADS, OPENBLAS_NUM_THREADS).
# Param container_cpu_affinity: prints the CPU list the caller may run on, in
#   the `taskset -c` format.

container_cpu_env_flags() {
	local -n _container_cpu_flags="$1"
	local key
	for key in INFINITO_WORKER_CPU OMP_NUM_THREADS OPENBLAS_NUM_THREADS; do
		if [[ -n "${!key:-}" ]]; then
			_container_cpu_flags+=(-e "${key}=${!key}")
		fi
	done
}

container_cpu_affinity() {
	awk '/^Cpus_allowed_list:/ { print $2 }' /proc/self/status
}
