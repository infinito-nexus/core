#!/usr/bin/env bash
# Evidence of a compose deploy in the standard flavor, read from the inner docker.
#
# Reads:
#   INFINITO_CONTAINER  infinito container whose inner docker holds the stacks

# Prints: "<container> <table> <line>" per line of /proc/<pid>/net/{tcp,tcp6,udp,udp6} of every running container with an IPv6 address
ipv6_listeners() {
	docker exec "${INFINITO_CONTAINER}" sh -c '
		docker ps --quiet |
			xargs -r docker inspect --format "{{.Name}} {{.State.Pid}} {{range .NetworkSettings.Networks}}{{.GlobalIPv6Address}}{{end}}" |
			while read -r name pid ip6; do
				case "${ip6}" in *:*) ;; *) continue ;; esac
				for table in tcp tcp6 udp udp6; do
					sed "s|^|${name#/} ${table} |" "/proc/${pid}/net/${table}"
				done
			done'
}

# Prints: the IPv6 rules of the inner docker's nftables firewall backend, or on the iptables backend its ip6tables filter rules with the forward policy, its source NAT chain and its raw prerouting chain
ipv6_firewall() {
	docker exec "${INFINITO_CONTAINER}" sh -c '
		nft list table ip6 docker-bridges 2>/dev/null || {
			ip6tables -S &&
				ip6tables -t nat -S POSTROUTING &&
				ip6tables -t raw -S PREROUTING
		}'
}
