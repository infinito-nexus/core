#!/command/with-contenv sh
# shellcheck shell=sh

seed="${HERMES_CONFIG_SEED}"
target="${HERMES_CONFIG_TARGET}"
env_file="$(dirname "$target")/.env"
mark='# role-managed'

if [ -f "$seed" ] && ! cp "$seed" "$target"; then
    echo "[infinito] could not seed $target from $seed" >&2
fi

if [ ! -f "$env_file" ]; then
    if ! : > "$env_file"; then
        echo "[infinito] could not create $env_file" >&2
        exit 1
    fi
fi

rewrite() {
    rest=$(grep -v -- "$2" "$env_file") && rc=0 || rc=$?
    if [ "$rc" -gt 1 ]; then
        echo "[infinito] could not read $env_file, leaving $1 untouched" >&2
        return 1
    fi
    tmp=$(mktemp "${env_file}.tmp.XXXXXX") || {
        echo "[infinito] could not create a temporary file for $env_file" >&2
        return 1
    }
    if ! (
        [ -z "$rest" ] || printf '%s\n' "$rest" || exit 1
        [ -z "$3" ] || printf '%s\n' "$3" || exit 1
    ) > "$tmp"; then
        rm -f "$tmp"
        echo "[infinito] could not write $1 to $env_file; original preserved" >&2
        return 1
    fi
    if ! chown --reference="$env_file" "$tmp" 2>/dev/null; then
        rm -f "$tmp"
        echo "[infinito] could not preserve ownership of $env_file; original preserved" >&2
        return 1
    fi
    chmod --reference="$env_file" "$tmp" 2>/dev/null || {
        rm -f "$tmp"
        echo "[infinito] could not preserve permissions of $env_file; original preserved" >&2
        return 1
    }
    if ! mv -f "$tmp" "$env_file"; then
        rm -f "$tmp"
        echo "[infinito] could not replace $env_file; original preserved" >&2
        return 1
    fi
}

set_managed() {
    if printf %s "$2" | grep -Eq '[[:space:]]|\$\{'; then
        echo "[infinito] refusing to write $1: the value holds characters a dotenv line cannot carry" >&2
        return 1
    fi
    rewrite "$1" "^$1=" "$1=$2 $mark"
}

drop_managed() {
    rewrite "$1" "^$1=.* $mark\$" ""
}

has_hand_set() {
    awk -v name="$1" -v marker="$mark" \
        '$0 ~ ("^[[:space:]]*(export[[:space:]]+)?" name "[[:space:]]*=") && $0 !~ (" " marker "$") { found=1 } \
        END { exit(found ? 0 : 1) }' "$env_file"
}

truthy() {
    case "$(printf %s "$1" | tr '[:upper:]' '[:lower:]' | tr -d "\"'")" in
    true | 1 | yes) return 0 ;;
    esac
    return 1
}

legacy_encryption() {
    persistent=$(sed -n 's/^[[:space:]]*\(export[[:space:]]\+\)\?MATRIX_ENCRYPTION[[:space:]]*=[[:space:]]*\([^[:space:]#]*\).*$/\2/p' "$env_file" | tail -n 1)
    if grep -Eq '^[[:space:]]*(export[[:space:]]+)?MATRIX_ENCRYPTION[[:space:]]*=' "$env_file"; then
        truthy "$persistent"
        return $?
    fi
    truthy "${MATRIX_ENCRYPTION:-}"
}

case "${HERMES_MATRIX_E2EE_MODE:-}" in
off | optional | required)
    set_managed MATRIX_E2EE_MODE "$HERMES_MATRIX_E2EE_MODE" || exit 1
    ;;
auto)
    if has_hand_set MATRIX_E2EE_MODE; then
        drop_managed MATRIX_E2EE_MODE || exit 1
    elif legacy_encryption; then
        set_managed MATRIX_E2EE_MODE required || exit 1
    else
        set_managed MATRIX_E2EE_MODE optional || exit 1
    fi
    ;;
"")
    ;;
*)
    echo "[infinito] refusing unknown HERMES_MATRIX_E2EE_MODE=$HERMES_MATRIX_E2EE_MODE" >&2
    exit 1
    ;;
esac

if [ -n "${MATRIX_FREE_RESPONSE_ROOMS:-}" ]; then
    set_managed MATRIX_FREE_RESPONSE_ROOMS "$MATRIX_FREE_RESPONSE_ROOMS" || exit 1
else
    drop_managed MATRIX_FREE_RESPONSE_ROOMS || exit 1
fi
exit 0
