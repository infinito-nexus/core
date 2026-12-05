#!/usr/bin/env bash
url="${!#}"
fmt=""
prev=""
follow=no
for arg in "$@"; do
	if [ "${prev}" = -w ]; then fmt="${arg}"; fi
	if [ "${arg}" = --location ]; then follow=yes; fi
	prev="${arg}"
done
code=000
target=""
rc=0
while true; do
	printf '%s follow=%s\n' "${url}" "${follow}" >&2
	answer=""
	routed=no
	while IFS=$'\t' read -r route_url route_answer; do
		if [ "${route_url}" = "${url}" ]; then
			answer="${route_answer}"
			routed=yes
			break
		fi
	done <<<"${PROBE_ROUTES:-}"
	if [ "${routed}" = no ]; then
		target=""
		rc=28
		break
	fi
	code="${answer%% *}"
	target="${answer#* }"
	if [ "${follow}" = no ] || [ "${code#3}" = "${code}" ]; then break; fi
	hops=$((${hops:-0} + 1))
	if [ "${hops}" -gt 50 ]; then
		rc=47
		break
	fi
	url="${target}"
done
out="${fmt//'%{http_code}'/${code}}"
printf '%s' "${out//'%{redirect_url}'/${target}}"
exit "${rc}"
