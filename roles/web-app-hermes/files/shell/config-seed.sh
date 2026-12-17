#!/command/with-contenv sh
# shellcheck shell=sh

seed="${HERMES_CONFIG_SEED}"
target="${HERMES_CONFIG_TARGET}"
env_file="$(dirname "$target")/.env"
mark='# role-managed'

if [ -f "$seed" ] && ! cp "$seed" "$target"; then
    echo "[infinito] could not seed $target from $seed" >&2
fi

[ -f "$env_file" ] || exit 0

rewrite() {
    rest=$(grep -v -- "$2" "$env_file") && rc=0 || rc=$?
    if [ "$rc" -gt 1 ]; then
        echo "[infinito] could not read $env_file, leaving $1 untouched" >&2
        return 1
    fi
    { [ -z "$rest" ] || printf '%s\n' "$rest"; [ -z "$3" ] || printf '%s\n' "$3"; } > "$env_file" ||
        echo "[infinito] could not write $1 to $env_file" >&2
}

set_managed() {
    case "$2" in
    *[!A-Za-z0-9_.,:!@=/-]*)
        echo "[infinito] refusing to write $1: the value holds characters a dotenv line cannot carry" >&2
        return 0
        ;;
    esac
    rewrite "$1" "^$1=" "$1=$2 $mark"
}

drop_managed() {
    rewrite "$1" "^$1=.* $mark\$" ""
}

has_hand_set() {
    grep -q -- "^$1=" "$env_file" && ! grep -q -- "^$1=.* $mark\$" "$env_file"
}

truthy() {
    case "$(printf %s "$1" | tr '[:upper:]' '[:lower:]' | tr -d '"')" in
    true | 1 | yes) return 0 ;;
    esac
    return 1
}

legacy_encryption() {
    truthy "$(sed -n 's/^MATRIX_ENCRYPTION=\([^ #]*\).*/\1/p' "$env_file" | tail -n 1)" ||
        truthy "${MATRIX_ENCRYPTION:-}"
}

case "${HERMES_MATRIX_E2EE_MODE:-}" in
off | optional | required)
    set_managed MATRIX_E2EE_MODE "$HERMES_MATRIX_E2EE_MODE"
    ;;
auto)
    if has_hand_set MATRIX_E2EE_MODE; then
        :
    elif legacy_encryption; then
        set_managed MATRIX_E2EE_MODE required
    else
        set_managed MATRIX_E2EE_MODE optional
    fi
    ;;
esac

if [ -n "${MATRIX_FREE_RESPONSE_ROOMS:-}" ]; then
    set_managed MATRIX_FREE_RESPONSE_ROOMS "$MATRIX_FREE_RESPONSE_ROOMS"
else
    drop_managed MATRIX_FREE_RESPONSE_ROOMS
fi
exit 0
