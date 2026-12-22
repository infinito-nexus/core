#!/bin/sh

script_dir="$(dirname "$0")"

skipped_stacks="$*"

redact() {
    python3 -I "$script_dir/redact.py" "$script_dir/redaction.json"
}

stack_skipped() {
    for skipped_stack in $skipped_stacks
    do
        [ "$1" = "$skipped_stack" ] && return 0
    done
    return 1
}

keep_watched() {
    if [ -z "$skipped_stacks" ]; then
        cat
        return
    fi
    while read -r container_ref; do
        [ -n "$container_ref" ] || continue
        container_stack="$(container inspect --type container "$container_ref" \
            --format '{{ index .Config.Labels "com.docker.compose.project" }}{{ index .Config.Labels "com.docker.stack.namespace" }}' \
            </dev/null 2>/dev/null)"
        stack_skipped "$container_stack" || echo "$container_ref"
    done
}

docker_ps_grep_unhealthy="$(container ps --filter health=unhealthy --format '{{.Names}}' | keep_watched)"
docker_ps_grep_exited="$(container ps --filter status=exited --format '{{.ID}}' | keep_watched)"

swarm_state="$(container info --format '{{.Swarm.LocalNodeState}}' 2>/dev/null || echo inactive)"
is_manager="$(container info --format '{{.Swarm.ControlAvailable}}' 2>/dev/null || echo false)"

exitcode=0
summary=""

if [ -n "$docker_ps_grep_unhealthy" ]; then
    echo "❌ Some docker containers are unhealthy:"
    echo "$docker_ps_grep_unhealthy"
    echo

    for container_name in $docker_ps_grep_unhealthy
    do
        echo "------------------------------------------------------------"
        echo "🔍 Last 200 log lines for unhealthy container: $container_name"
        echo "------------------------------------------------------------"
        { container logs --tail 200 "$container_name" 2>&1 || echo "⚠️ Failed to fetch logs for $container_name"; } | redact
        echo

        summary="$summary\n - $container_name (unhealthy)"
    done

    if [ "$exitcode" -lt 1 ]; then
        exitcode=1
    fi
fi

if [ "$swarm_state" != "active" ] && [ -n "$docker_ps_grep_exited" ]; then
    for container_id in $docker_ps_grep_exited
    do
        container_exit_code="$(container inspect --type container "$container_id" --format='{{.State.ExitCode}}')"
        container_name="$(container inspect --type container "$container_id" --format='{{.Name}}')"
        container_name="${container_name#/}"

        if [ "$container_exit_code" -ne "0" ]; then
            echo "❌ Container $container_name exited with code $container_exit_code"
            echo "------------------------------------------------------------"
            echo "🔍 Last 200 log lines for exited container: $container_name"
            echo "------------------------------------------------------------"
            { container logs --tail 200 "$container_name" 2>&1 || echo "⚠️ Failed to fetch logs for $container_name"; } | redact
            echo

            summary="$summary\n - $container_name (exited: $container_exit_code)"

            if [ "$exitcode" -lt 2 ]; then
                exitcode=2
            fi
        fi
    done
fi

if command -v container >/dev/null 2>&1; then
    if [ "$swarm_state" = "active" ] && [ "$is_manager" = "true" ]; then
        swarm_candidates="$(container service ls --format '{{.Name}} {{.Replicas}}' 2>/dev/null \
            | awk '{
                split($2, a, "/");
                if (a[1] != a[2]) {
                    print $1 " " $2;
                }
            }')"
        swarm_problems=""
        while read -r service_name replicas; do
            [ -z "$service_name" ] && continue
            stack_skipped "${service_name%%_*}" && continue
            task_states="$(container service ps --no-trunc "$service_name" --format '{{.Name}}|{{.DesiredState}}|{{.CurrentState}}' 2>/dev/null)"
            if printf '%s\n' "$task_states" | awk -F'|' '
                {
                    n = ++seen[$1]
                    if (n == 1) { slots[++count] = $1; desired[$1] = $2; current[$1] = $3 }
                    else if (n == 2) clean_exit[$1] = ($2 ~ /Shutdown/ && $3 ~ /Complete/)
                }
                END {
                    for (i = 1; i <= count; i++) {
                        slot = slots[i]
                        if (desired[slot] ~ /Shutdown/ && current[slot] ~ /Complete/) done_ok = 1
                        else if (desired[slot] ~ /Running|Ready/ && clean_exit[slot] &&
                            current[slot] ~ /^(New|Pending|Allocated|Assigned|Accepted|Preparing|Ready|Starting|Running) .*second/) done_ok = 1
                        else if (desired[slot] ~ /Running|Ready/) pending = 1
                        else bad = 1
                    }
                    exit (done_ok && !pending && !bad) ? 0 : 1
                }'; then
                continue
            fi
            swarm_problems="${swarm_problems:+$swarm_problems
}$service_name $replicas"
        done <<EOF
$swarm_candidates
EOF
        if [ -n "$swarm_problems" ]; then
            echo "❌ Swarm services not fully converged:"
            echo "$swarm_problems"
            echo
            while read -r service_name replicas; do
                echo "------------------------------------------------------------"
                echo "🔍 Recent tasks for swarm service: $service_name ($replicas)"
                echo "------------------------------------------------------------"
                container service ps --no-trunc "$service_name" 2>&1 | head -20 \
                    || echo "⚠️ Failed to fetch tasks for $service_name"
                summary="$summary\n - $service_name (swarm replicas $replicas)"
            done <<EOF
$swarm_problems
EOF
            if [ "$exitcode" -lt 1 ]; then
                exitcode=1
            fi
        fi
    fi
fi

if [ "$exitcode" -ne "0" ]; then
    echo "============================================================"
    echo "🚨 SUMMARY: Unhealthy / Failed Docker Containers"
    echo "============================================================"
    if [ -n "$summary" ]; then
        printf "%b\n" "$summary"
    else
        echo " - (no details collected)"
    fi
    echo "============================================================"
    exit $exitcode
fi

echo "✅ All docker containers are healthy."
exit 0
