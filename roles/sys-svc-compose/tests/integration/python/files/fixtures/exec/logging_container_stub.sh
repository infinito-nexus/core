#!/usr/bin/env bash
echo "$*" >> "${EXEC_LOG}"
cat > "${EXEC_LOG}.stdin"
exit "${EXEC_RC}"
