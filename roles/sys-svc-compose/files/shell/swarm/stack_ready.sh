#!/usr/bin/env bash
set -euo pipefail

: "${STACK:?STACK env var is required}"
: "${FATAL_GRACE:?FATAL_GRACE env var is required}"
: "${DEPLOY_SINCE:=}"
: "${DEPLOYED_SERVICES:=}"
: "${SEED_WAIT_LABEL:=}"
: "${SHOW_SERVICE_LOGS:=}"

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

report_tasks() {
	local ps rows
	if ! ps=$(timeout 15 docker service ps --no-trunc \
		--format '{{.Name}} desired={{.DesiredState}} current={{.CurrentState}} error={{.Error}}' "$1" 2>&1); then
		printf '  %s: docker service ps failed: %s\n' "$1" "$ps" >&2
		return 0
	fi
	rows="$(printf '%s\n' "$ps" | head -10)"
	[ -n "${rows}" ] || return 0
	printf '%s\n' "${rows}" | sed 's/^/  /' >&2
	report_task_states "$1"
}

report_task_states() {
	local ids inspect
	if ! ids=$(timeout 15 docker service ps --no-trunc --format '{{.ID}}' "$1" 2>/dev/null); then
		return 0
	fi
	ids="$(printf '%s\n' "${ids}" | head -10 | tr '\n' ' ')"
	[ -n "${ids// /}" ] || return 0
	# shellcheck disable=SC2086
	if ! inspect=$(timeout 15 docker inspect --type task ${ids} \
		--format '{{.ID}} state={{.Status.State}} since={{.Status.Timestamp}} msg={{.Status.Message}}' 2>&1); then
		printf '  %s: task state dump failed: %s\n' "$1" "${inspect}" >&2
		return 0
	fi
	[ -n "${inspect}" ] || return 0
	printf '%s\n' "${inspect}" | sed 's/^/    /' >&2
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
			if ($3 == "") { if (!newest) ended[$1] = 1; next }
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

waits_for_seed() {
	local label
	[ -n "${SEED_WAIT_LABEL}" ] || return 1
	label=$(timeout 15 docker service inspect \
		--format "{{index .Spec.Labels \"${SEED_WAIT_LABEL}\"}}" "$1" 2>/dev/null) || return 1
	[ "$label" = "true" ]
}

# Param: $1 service
oneshot_in_flight() {
	local condition
	condition=$(timeout 15 docker service inspect \
		--format '{{.Spec.TaskTemplate.RestartPolicy.Condition}}' "$1" 2>/dev/null) || return 1
	case "$condition" in
	on-failure | none) ;;
	*) return 1 ;;
	esac
	! is_completed_oneshot "$1" && ! has_fatal_task "$1"
}

started_awaiting_seed() {
	local states
	states=$(timeout 15 docker service ps "$1" \
		--filter desired-state=running \
		--format '{{.CurrentState}}' 2>/dev/null) || return 1
	printf '%s\n' "$states" | awk '/^(Running|Starting)/ { n++ } END { print n + 0 }'
}

if ! services=$(timeout 15 docker stack services --format '{{.Name}} {{.Replicas}}' "$STACK"); then
	echo "not converged: docker stack services failed or timed out for ${STACK}" >&2
	exit 1
fi

mapfile -t service_names < <(printf '%s\n' "$services" | awk 'NF {print $1}')
latched=""
updating=""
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
			continue
		fi
		case "$state" in
		none | completed) ;;
		paused | rollback_paused | rollback_started | rollback_completed)
			latched="${latched} ${name}(${state})"
			;;
		updating)
			updating="${updating} ${name}(${state})"
			;;
		*)
			unknown="${unknown} ${name}(${state})"
			;;
		esac
	done <<<"$update_states"
fi

if [ -n "$latched" ]; then
	echo "update latched:${latched}; it cannot leave this state without another stack deploy" >&2
	printf '%s\n' "$latched" | tr ' ' '\n' | sed 's/(.*//' | while read -r svc; do
		[ -n "$svc" ] || continue
		report_tasks "$svc"
	done
	exit 2
fi

if [ -n "$unknown" ]; then
	echo "not converged: unrecognised update state, treated as in flight:${unknown}" >&2
	updating="${updating}${unknown}"
fi

if [ -n "$updating" ]; then
	echo "not converged: rolling update still in flight:${updating}" >&2
	printf '%s\n' "$updating" | tr ' ' '\n' | sed 's/(.*//' | while read -r svc; do
		[ -n "$svc" ] || continue
		report_tasks "$svc"
	done
	exit 1
fi

not_running=""
while read -r name reps; do
	[ -n "$name" ] || continue
	reps="${reps%% *}"
	if awk -v r="$reps" 'BEGIN { split(r, a, "/"); exit (a[1] == a[2]) ? 0 : 1 }'; then
		desired=$(awk -v r="$reps" 'BEGIN { split(r, a, "/"); print a[2] }')
		[ "$(running_current_spec "$name")" = "$desired" ] && continue
	fi
	if waits_for_seed "$name"; then
		desired=$(awk -v r="$reps" 'BEGIN { split(r, a, "/"); print a[2] }')
		[ "$(started_awaiting_seed "$name")" = "$desired" ] && continue
	fi
	is_completed_oneshot "$name" && continue
	not_running="$not_running $name"
done <<<"$services"

if [ -n "$not_running" ]; then
	echo "not converged:$not_running" >&2
	busy_oneshot=""
	for svc in "${service_names[@]}"; do
		if oneshot_in_flight "$svc"; then
			busy_oneshot="$svc"
			break
		fi
	done
	fatal=0
	for svc in $not_running; do
		report_tasks "$svc"
		if [ -n "$busy_oneshot" ] && [ "$svc" != "$busy_oneshot" ]; then
			echo "waiting: $svc until the one-shot $busy_oneshot completes" >&2
		elif has_fatal_task "$svc"; then
			echo "stuck: $svc" >&2
			if [ "${SHOW_SERVICE_LOGS}" = "1" ]; then
				timeout 15 docker service logs --no-task-ids --tail 15 "$svc" 2>&1 | sed 's/^/    log: /' >&2 || true # nocheck: shell-or-true -- the log tail is diagnostics only
			fi
			fatal=1
		fi
	done
	if [ "$fatal" -ne 0 ]; then
		exit 2
	fi
	exit 1
fi

printf '%s\n' "$services" | sed 's/^/  converged: /' >&2
if [ ${#service_names[@]} -gt 0 ]; then
	for svc in "${service_names[@]}"; do
		report_task_states "$svc"
	done
fi
