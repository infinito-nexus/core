#!/bin/sh
cat >"${RULES_FILE:?}"
exit "${RESTORE_STATUS:?}"
