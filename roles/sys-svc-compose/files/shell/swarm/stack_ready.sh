#!/usr/bin/env bash
set -euo pipefail

: "${STACK:?STACK env var is required}"
: "${FATAL_GRACE:?FATAL_GRACE env var is required}"
: "${STEADY_SECONDS:?STEADY_SECONDS env var is required}"
: "${DEPLOY_SINCE:=}"
: "${DEPLOYED_SERVICES:=}"

is_completed_oneshot() {
	local ps
	ps=$(timeout 15 docker service ps --no-trunc \
		--format '{{.Name}}|{{.DesiredState}}|{{.CurrentState}}' "$1" 2>/dev/null) || return 1
	[ -n "$ps" ] || return 1
	awk -F'|' '
		!seen[$1]++ {
			if ($2 ~ /Running/ || $2 ~ /Ready/) pending = 1
			else if ($2 ~ /Shutdown/ && $3 ~ /Complete/) done_ok = 1
			else bad = 1
		}
		END { exit (done_ok && !pending && !bad) ? 0 : 1 }
	' <<<"$ps"
}

name_for_diagnosis() {
	printf 'diagnose:' >&2
	printf ' label=com.docker.swarm.service.name=%s' "$@" >&2
	printf '\n' >&2
}

churned_past_grace() {
	local now updated
	now=$(date +%s)
	updated=$(timeout 15 docker service inspect \
		--format '{{.UpdatedAt.Unix}}' "$1" 2>/dev/null) || return 1
	case "$updated" in
	'' | *[!0-9]*) return 1 ;;
	esac
	[ "$((now - updated))" -ge "$FATAL_GRACE" ]
}

has_fatal_task() {
	local ps grace=0
	churned_past_grace "$1" && grace=1
	ps=$(timeout 15 docker service ps --no-trunc \
		--format '{{.Name}}|{{.CurrentState}}|{{.Error}}' "$1" 2>/dev/null) || return 1
	[ -n "$ps" ] || return 1
	awk -F'|' -v grace="$grace" '
		{
			if (ended[$1]) next
			newest = !seen[$1]++
			if ($3 == "") { if (!newest || $2 ~ /^Running/) ended[$1] = 1; next }
			waits = $3 ~ /dial tcp .*(connection refused|i\/o timeout|no route to host)/ || (!grace && $3 ~ /nodes? not available for new tasks/)
			if (newest && $2 ~ /^(Rejected|Pending)/ && !waits) fatal = 1
			if (++errs[$1] >= 3 && grace) fatal = 1
		}
		END { exit fatal ? 0 : 1 }
	' <<<"$ps"
}

inspect_update_states() {
	timeout 15 docker service inspect \
		--format '{{.Spec.Name}} {{if .UpdateStatus}}{{.UpdateStatus.State}}{{else}}none{{end}} {{with .UpdateStatus}}{{with .StartedAt}}{{.Unix}}{{else}}-{{end}}{{else}}-{{end}}' \
		"$@" 2>/dev/null && return 0
	timeout 15 docker service inspect \
		--format '{{.Spec.Name}} {{if .UpdateStatus}}{{.UpdateStatus.State}}{{else}}none{{end}} -' \
		"$@" 2>/dev/null
}

started_before_deploy() {
	case "${DEPLOY_SINCE}${1}" in
	'' | *[!0-9]*) return 1 ;;
	esac
	[ "$1" -lt "$DEPLOY_SINCE" ]
}

deploy_touched() {
	case " ${DEPLOYED_SERVICES} " in
	*" $1 "*) return 0 ;;
	*) return 1 ;;
	esac
}

running_current_spec() {
	local states
	states=$(timeout 15 docker service ps "$1" \
		--filter desired-state=running \
		--format '{{.CurrentState}}' 2>/dev/null) || return 1
	printf '%s\n' "$states" | awk '/^Running/ { n++ } END { print n + 0 }'
}

replaced_a_failed_task_just_now() {
	local ps
	ps=$(timeout 15 docker service ps --no-trunc \
		--format '{{.Name}}|{{.CurrentState}}|{{.Error}}' "$1" 2>/dev/null) || return 0
	awk -F'|' -v steady="$STEADY_SECONDS" '
		!seen[$1]++ {
			split($2, state, " ")
			fresh[$1] = $2 ~ /^Running less than a second/ || ($2 ~ /^Running [0-9]+ seconds? / && state[2] < steady)
			next
		}
		fresh[$1] && $3 != "" { flapping = 1 }
		END { exit flapping ? 0 : 1 }
	' <<<"$ps"
}

if ! services=$(timeout 15 docker stack services --format '{{.Name}} {{.Replicas}}' "$STACK"); then
	echo "not converged: docker stack services failed or timed out for ${STACK}" >&2
	exit 1
fi

mapfile -t service_names < <(printf '%s\n' "$services" | awk 'NF {print $1}')
latched=""
latched_names=()
updating=""
updating_names=()
unknown=""
if [ ${#service_names[@]} -gt 0 ]; then
	if ! update_states=$(inspect_update_states "${service_names[@]}"); then
		sleep 2
		if ! update_states=$(inspect_update_states "${service_names[@]}"); then
			echo "not converged: docker service inspect failed or timed out twice for ${STACK}" >&2
			exit 1
		fi
	fi
	while read -r name state started; do
		[ -n "$name" ] || continue
		if [ "$state" = "completed" ] && started_before_deploy "$started" &&
			deploy_touched "$name"; then
			updating="${updating} ${name}(pending)"
			updating_names+=("$name")
			continue
		fi
		case "$state" in
		none | completed) ;;
		paused | rollback_paused | rollback_started | rollback_completed)
			latched="${latched} ${name}(${state})"
			latched_names+=("$name")
			;;
		updating)
			updating="${updating} ${name}(${state})"
			updating_names+=("$name")
			;;
		*)
			unknown="${unknown} ${name}(${state})"
			updating_names+=("$name")
			;;
		esac
	done <<<"$update_states"
fi

if [ -n "$latched" ]; then
	echo "update latched:${latched}; it cannot leave this state without another stack deploy" >&2
	name_for_diagnosis "${latched_names[@]}"
	exit 2
fi

if [ -n "$unknown" ]; then
	echo "not converged: unrecognised update state, treated as in flight:${unknown}" >&2
	updating="${updating}${unknown}"
fi

if [ -n "$updating" ]; then
	echo "not converged: rolling update still in flight:${updating}" >&2
	name_for_diagnosis "${updating_names[@]}"
	exit 1
fi

not_running=()
while read -r name reps; do
	[ -n "$name" ] || continue
	if awk -v r="$reps" 'BEGIN { split(r, a, "/"); exit (a[1] == a[2]) ? 0 : 1 }'; then
		desired=$(awk -v r="$reps" 'BEGIN { split(r, a, "/"); print a[2] }')
		[ "$(running_current_spec "$name")" = "$desired" ] &&
			! replaced_a_failed_task_just_now "$name" && continue
	fi
	is_completed_oneshot "$name" && continue
	not_running+=("$name")
done <<<"$services"

if [ ${#not_running[@]} -gt 0 ]; then
	echo "not converged: ${not_running[*]}" >&2
	fatal=0
	for svc in "${not_running[@]}"; do
		if has_fatal_task "$svc"; then
			echo "stuck: $svc" >&2
			fatal=1
		fi
	done
	name_for_diagnosis "${not_running[@]}"
	if [ "$fatal" -ne 0 ]; then
		exit 2
	fi
	exit 1
fi

printf '%s\n' "$services" | sed 's/^/  converged: /' >&2
