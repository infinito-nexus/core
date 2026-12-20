#!/usr/bin/env bash
# Param container_cpu_env_flags: appends one `-e KEY=VALUE` pair to the array
#   named by $1 per worker variable the caller set (INFINITO_WORKER_CPU,
#   OMP_NUM_THREADS, OPENBLAS_NUM_THREADS).
# Param container_cpu_pin: appends `taskset -c <list>` to the array named by $1,
#   the CPU list the caller may run on; nothing on a host without
#   /proc/self/status (macOS).

container_cpu_env_flags() {
	local -n _container_cpu_flags="$1"
	local key
	for key in INFINITO_WORKER_CPU OMP_NUM_THREADS OPENBLAS_NUM_THREADS; do
		if [[ -n "${!key:-}" ]]; then
			_container_cpu_flags+=(-e "${key}=${!key}")
		fi
	done
}

container_cpu_pin() {
	local -n _container_cpu_pin="$1"
	local cpus
	[[ -r /proc/self/status ]] || return 0
	cpus="$(awk '/^Cpus_allowed_list:/ { print $2 }' /proc/self/status)"
	if [[ -n "${cpus}" ]]; then
		_container_cpu_pin+=(taskset -c "${cpus}")
	fi
}
