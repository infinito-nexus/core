#!/bin/bash
set -euo pipefail

actionInstall() {
    echo "installed" >./data/config.php
    setPermissions
    echo "seeded"
}

setPermissions() {
    chown -R www-data:www-data "${CUSTOM_RESOURCE_LIST[@]}"
}

CUSTOM_RESOURCE_LIST=(
    "./data"
    "./custom"
)

actionInstall
