#!/usr/bin/env bash
# Evidence of a deploy's IP flavor, read from an inner docker.

# Reads: "<network> <subnet>..." lines on stdin, as upgrade_networks prints them
# Prints: "<network> <IPv4 subnet>..." per line, sorted
ipv4_subnets() {
	awk '{ line = $1; for (i = 2; i <= NF; i++) if ($i ~ /\./) line = line " " $i; print line }' | sort
}

# Param: $1 the infinito container, or a Swarm node
# Returns: non-zero when it holds no dockerd binary; an installed dockerd that is down returns 0
ipv6_inner_dockerd() {
	docker exec "${1:?ipv6_inner_dockerd needs the container}" sh -c 'command -v dockerd' >/dev/null
}

# Param: $1 container whose inner docker holds the stacks: the infinito container, or a Swarm node
# Prints: "<container> <table> <line>" per line of /proc/<pid>/net/{tcp,tcp6,udp,udp6} of every running container with an IPv6 address that does not run with net.ipv6.conf.all.disable_ipv6=1, since Docker still reports an address it never configured there
# Prints on stderr: "[ipv6-off] <container> holds <count> IPv6 addresses" per container that runs with it, counted in /proc/<pid>/net/if_inet6 without the loopback
# Returns: 1 when such a container holds one
ipv6_listeners() {
	docker exec "${1:?ipv6_listeners needs the container}" sh -c '
		docker ps --quiet |
			xargs -r docker inspect --format "{{.Name}} {{.State.Pid}} ipv6_off={{index .HostConfig.Sysctls \"net.ipv6.conf.all.disable_ipv6\"}} {{range .NetworkSettings.Networks}}{{.GlobalIPv6Address}}{{end}}" |
			{
				leaked=0
				while read -r name pid ipv6_off ip6; do
					if [ "${ipv6_off}" = "ipv6_off=1" ]; then
						count="$(grep -vc " lo$" "/proc/${pid}/net/if_inet6")"
						echo "[ipv6-off] ${name#/} holds ${count} IPv6 addresses" >&2
						case "${count}" in "" | 0) ;; *) leaked=1 ;; esac
						continue
					fi
					case "${ip6}" in *:*) ;; *) continue ;; esac
					for table in tcp tcp6 udp udp6; do
						sed "s|^|${name#/} ${table} |" "/proc/${pid}/net/${table}"
					done
				done
				exit "${leaked}"
			}'
}

# Param: $1 container whose inner docker holds the stacks: the infinito container, or a Swarm node
# Prints: "<network> <driver> ipv6=<true|false> <subnet>..." per network of the inner docker
ipv6_networks() {
	docker exec "${1:?ipv6_networks needs the container}" sh -c '
		docker network ls --quiet |
			xargs -r docker network inspect --format "{{.Name}} {{.Driver}} ipv6={{.EnableIPv6}}{{range .IPAM.Config}} {{.Subnet}}{{end}}"'
}

# Param: $1 container whose inner docker holds the stacks: the infinito container, or a Swarm node
# Prints: ipv6_networks of the inner docker, then "<container> <address>..." per running container
# Returns: 1 when a network enables IPv6 or a container holds an IPv6 address
ipv6_absent() {
	local networks addresses
	networks="$(ipv6_networks "${1:?ipv6_absent needs the container}")"
	addresses="$(docker exec "$1" sh -c '
		docker ps --quiet |
			xargs -r docker inspect --format "{{.Name}}{{range .NetworkSettings.Networks}} {{.GlobalIPv6Address}}{{end}}"')"
	printf '%s\n' "${networks}" "${addresses}"
	if grep -F ' ipv6=true' <<<"${networks}" >&2; then
		echo "[ERROR] the networks above of $1 still enable IPv6" >&2
		return 1
	fi
	if grep -E ' [0-9a-f]*:[0-9a-f:]*' <<<"${addresses}" >&2; then
		echo "[ERROR] the containers above of $1 still hold an IPv6 address" >&2
		return 1
	fi
}

# Param: $1 Swarm manager whose inner docker runs the services
# Param: $2 image of a glibc client that ships getent
# Prints: "<service> <network> <address>" per address the overlay's DNS returns for a service name, for every service on a dual-stack overlay
ipv6_service_dns() {
	docker exec --env "CLIENT=${2:?ipv6_service_dns needs the glibc client}" "${1:?ipv6_service_dns needs the manager}" sh -c '
		docker service ls --quiet |
			xargs -r docker service inspect --format "{{.Spec.Name}}{{range .Spec.TaskTemplate.Networks}} {{.Target}}{{end}}" |
			while read -r service networks; do
				for network in ${networks}; do
					docker network inspect --format "{{.Name}} {{.EnableIPv6}}" "${network}"
				done |
					while read -r name ipv6; do
						[ "${ipv6}" = "true" ] || continue
						docker run --rm --network "${name}" "${CLIENT}" getent ahosts "${service}" |
							while read -r address _; do echo "${service} ${name} ${address}"; done |
							sort -u
					done
			done'
}

# Param: $1 container whose inner docker holds the stacks: the infinito container, or a Swarm node
# Prints: the IPv6 rules of the inner docker's nftables firewall backend, or on the iptables backend the IPv6 forwarding value, its ip6tables filter rules with the forward policy, its source NAT chain and its raw prerouting chain
# Returns: 1 when the iptables backend forwards IPv6 without the forward policy DROP
ipv6_firewall() {
	local rules
	rules="$(docker exec "${1:?ipv6_firewall needs the container}" sh -c '
		nft list table ip6 docker-bridges 2>/dev/null || {
			sysctl net.ipv6.conf.all.forwarding &&
				ip6tables -S &&
				ip6tables -t nat -S POSTROUTING &&
				ip6tables -t raw -S PREROUTING
		}')"
	printf '%s\n' "${rules}"
	if grep -qxF 'net.ipv6.conf.all.forwarding = 1' <<<"${rules}" && ! grep -qxF -- '-P FORWARD DROP' <<<"${rules}"; then
		echo "[ERROR] $1 forwards IPv6 between any two of its interfaces: its ip6tables forward policy is not DROP" >&2
		return 1
	fi
}
