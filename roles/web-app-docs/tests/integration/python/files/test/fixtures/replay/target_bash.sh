#!/bin/sh
cat >/dev/null
printf 'INFINITO_INVENTORY_DIR=/root/inventories/localhost\n' >.env
touch "${REPLAYED}"
