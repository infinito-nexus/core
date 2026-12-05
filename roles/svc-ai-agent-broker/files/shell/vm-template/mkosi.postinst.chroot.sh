#!/bin/sh
set -euf

fetch() {
    curl --retry 3 --retry-all-errors --retry-delay 2 --connect-timeout 10 --max-time 300 -fsSL "$1" -o "$3"
    printf '%s  %s\n' "$2" "$3" | sha256sum --strict -c -
}

mkdir -p "$VM_DOWNLOAD_DIR"
IFS=,
for entry in $VM_NPM_TARBALLS; do
    url="${entry#*:}"
    tarball="$VM_DOWNLOAD_DIR/${url##*/}"
    fetch "$url" "${entry%%:*}" "$tarball"
    npm install --global --ignore-scripts "$tarball"
done
act_tarball="$VM_DOWNLOAD_DIR/act.tgz"
fetch "$VM_ACT_URL" "$VM_ACT_SHA256" "$act_tarball"
tar -xzf "$act_tarball" -C /usr/local/bin "$VM_ACT_BINARY"
rm -rf "$VM_DOWNLOAD_DIR"
