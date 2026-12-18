#!/bin/bash
# Args:
#   $1  BACKUPS_DIR  backup root without whitespace; the sudoers rule pins this value
#   $2  COMMAND      the rsync server command line of a pulling client without its leading
#                    `rsync`, split on spaces and never glob-expanded:
#                    --server --sender <short flags> [--numeric-ids|--timeout=N|--info=X]... . <source dir>/
set -euo pipefail

export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
readonly SHORT_FLAGS_RE='^-[vqlHogDtpAXrzcixdmnSWOJUNE]+(e([0-9]+\.[0-9]+|\.)[A-Za-z]*)?$'
readonly LONG_OPTION_RE='^--(numeric-ids|timeout=[0-9]+|info=[A-Za-z0-9,]+)$'
readonly PATH_CHARS_RE='^/[A-Za-z0-9./_-]*$'
readonly COMMAND_CHARS_RE='^[ A-Za-z0-9./_=,+:-]+$'

refuse() {
	echo "rsync_sender: refused: $1" >&2
	exit 1
}

[[ $# -eq 2 ]] || refuse "expected BACKUPS_DIR COMMAND"
[[ $1 =~ $PATH_CHARS_RE ]] || refuse "backup root '$1'"
backups_dir="$(realpath -e -- "$1")" || refuse "backup root '$1' missing"
[[ $2 =~ $COMMAND_CHARS_RE ]] || refuse "command characters"
read -ra argv <<<"$2"

[[ ${#argv[@]} -ge 5 ]] || refuse "expected --server --sender FLAGS . SOURCE"
[[ ${argv[0]} == --server && ${argv[1]} == --sender ]] || refuse "not a --server --sender invocation"
[[ ${argv[2]} =~ $SHORT_FLAGS_RE ]] || refuse "short flags '${argv[2]}'"
options=("${argv[2]}")

index=3
while [[ $index -lt ${#argv[@]} && ${argv[index]} != . ]]; do
	[[ ${argv[index]} =~ $LONG_OPTION_RE ]] || refuse "option '${argv[index]}'"
	options+=("${argv[index]}")
	index=$((index + 1))
done

[[ $((${#argv[@]} - index)) -eq 2 ]] || refuse "expected exactly one source after '.'"
source_arg="${argv[index + 1]}"
[[ $source_arg =~ $PATH_CHARS_RE && $source_arg == */ ]] || refuse "source '$source_arg'"
source_dir="$(realpath -e -- "$source_arg")" || refuse "source '$source_arg' missing"
[[ -d $source_dir && $source_dir == "$backups_dir"/* ]] || refuse "source '$source_arg' outside '$backups_dir'"

exec rsync --server --sender "${options[@]}" . "$source_dir/"
