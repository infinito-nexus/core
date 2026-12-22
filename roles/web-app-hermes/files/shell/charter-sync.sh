#!/command/with-contenv sh
# shellcheck shell=sh

repository="${HERMES_CHARTER_REPOSITORY:-}"
branch="${HERMES_CHARTER_BRANCH:-}"
clone="${HERMES_CHARTER_CLONE:-}"
source_dir="${HERMES_CHARTER_SOURCE:-}"
target="${HERMES_CHARTER_TARGET:-}"
skills_source="${HERMES_CHARTER_SKILLS_SOURCE:-}"
skills_target="${HERMES_CHARTER_SKILLS_TARGET:-}"

[ -n "$repository" ] || exit 0

export GIT_TERMINAL_PROMPT=0
export GIT_HTTP_LOW_SPEED_LIMIT=1000
export GIT_HTTP_LOW_SPEED_TIME=30

alarm() {
    echo "[infinito] CHARTER: $*" >&2
}

mirror() {
    git -c safe.directory="$clone" -C "$clone" "$@"
}

if [ -d "$clone/.git" ]; then
    if ! { mirror remote set-url origin "$repository" \
        && mirror fetch --quiet --depth 1 origin "$branch" \
        && mirror reset --quiet --hard FETCH_HEAD \
        && mirror clean --quiet -ffdx; }; then
        alarm "could not refresh $clone from $repository ($branch); the agent keeps the charter at $(mirror rev-parse --short HEAD 2>/dev/null)"
    fi
else
    rm -rf "$clone"
    if ! git clone --quiet --depth 1 --branch "$branch" "$repository" "$clone"; then
        alarm "could not clone $repository ($branch) and no earlier charter exists; the agent does not start without one"
        exit 1
    fi
fi

if [ ! -s "$source_dir/SOUL.md" ]; then
    alarm "$source_dir/SOUL.md is missing or empty; the agent does not start with the default persona"
    exit 1
fi

if ! cp -f "$source_dir"/*.md "$target"/; then
    alarm "could not copy the charter from $source_dir into $target"
    exit 1
fi

[ -n "$skills_source" ] || exit 0
if [ ! -d "$skills_source" ]; then
    alarm "$skills_source is missing; the agent starts without the charter's skills"
    exit 1
fi
if ! { rm -rf "$skills_target" && mkdir -p "$skills_target" && cp -R "$skills_source"/. "$skills_target"/; }; then
    alarm "could not copy the charter's skills from $skills_source into $skills_target"
    exit 1
fi
exit 0
