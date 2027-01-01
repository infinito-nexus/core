#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/test_keep_result.py
# Arguments:
#   $0     the shell that runs the program
#   $1     the folder that keeps results
#   $2     the name of this one, which tell_result.sh asks for
#   $3     the program
#   $4...  its arguments
# Input: that of the program
# Output: nothing, because the connection can lose it
set -eu

results="$1" result="$1/infinito-result-$2" program="$3" code=0
shift 3

umask 077
find "${results}" -maxdepth 1 -name 'infinito-result-*' -mmin +1440 -exec rm -rf -- {} + ||
    echo "An old result stays in ${results}" >&2
mkdir "${result}.new"
{
    read -r process _ </proc/self/stat
    echo "${process}" >"${result}.new/process"
    mv "${result}.new" "${result}"
    "$0" -c "${program}" "$0" "$@" 2>&1 >"${result}/printed" || code=$?
    echo "${code}" >"${result}/ended"
} | {
    tail -c 8192 >"${result}.said"
    mv "${result}.said" "${result}/said"
    mv "${result}/ended" "${result}/code"
}
