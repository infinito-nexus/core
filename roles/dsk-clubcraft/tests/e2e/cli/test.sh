#!/usr/bin/env bash
# shellcheck shell=bash
#
# Env (rendered into test.env from templates/test.env.j2):
#   CLUBCRAFT_BINARY         the launcher on PATH that points at the pinned build
#   CLUBCRAFT_DESKTOP_ENTRY  the application menu entry the role writes
#   CLUBCRAFT_VERSION        the pinned upstream release
#   MCP_CLAUDE_EXPECTED      whether dsk-gnt-claude is deployed on this host
#   MCP_CLAUDE_REGISTRY      the user-scope MCP registry claude writes
#   MCP_CODEX_EXPECTED       whether dsk-gnt-codex is deployed on this host
#   MCP_CODE_BINARY          the editor binary of the deployed flavor
#   MCP_CODE_EXPECTED        whether dsk-code is deployed on this host
#   MCP_SERVER_NAME          the name every client registers the server under
#   MCP_SUBCOMMAND           the subcommand that starts the stdio MCP server
#   MCP_USER_HOME            home of the workstation user that owns the registrations
set -euo pipefail

: "${CLUBCRAFT_BINARY:?}"
: "${CLUBCRAFT_DESKTOP_ENTRY:?}"
: "${CLUBCRAFT_VERSION:?}"
: "${MCP_CLAUDE_EXPECTED:?}"
: "${MCP_CLAUDE_REGISTRY:?}"
: "${MCP_CODEX_EXPECTED:?}"
: "${MCP_CODE_BINARY?}"
: "${MCP_CODE_EXPECTED:?}"
: "${MCP_SERVER_NAME:?}"
: "${MCP_SUBCOMMAND:?}"
: "${MCP_USER_HOME:?}"

echo "[dsk-clubcraft] the launcher points at the pinned build"
[[ -x "${CLUBCRAFT_BINARY}" ]]
[[ "$(realpath "${CLUBCRAFT_BINARY}")" == *"/${CLUBCRAFT_VERSION}/"* ]]

echo "[dsk-clubcraft] the menu entry starts the launcher"
grep -qx "Exec=${CLUBCRAFT_BINARY}" "${CLUBCRAFT_DESKTOP_ENTRY}"

echo "[dsk-clubcraft] the server completes an MCP initialize handshake"
library="$(mktemp -d)"
trap 'rm -rf "${library}"' EXIT
request='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"infinito-cli-test","version":"1"}}}'
reply="$(printf '%s\n' "${request}" | CLUBCRAFT_HOME="${library}" timeout 60 "${CLUBCRAFT_BINARY}" "${MCP_SUBCOMMAND}" || true)"
grep -q '"serverInfo"' <<<"${reply}"

if [[ "${MCP_CLAUDE_EXPECTED}" == "true" ]]; then
	echo "[dsk-clubcraft] claude carries the server"
	grep -q "\"${MCP_SERVER_NAME}\"" "${MCP_CLAUDE_REGISTRY}"
fi

if [[ "${MCP_CODEX_EXPECTED}" == "true" ]]; then
	echo "[dsk-clubcraft] codex carries the server"
	python3 -c 'import sys, tomllib; sys.exit(sys.argv[2] not in tomllib.load(open(sys.argv[1], "rb")).get("mcp_servers", {}))' \
		"${MCP_USER_HOME}/.codex/config.toml" "${MCP_SERVER_NAME}"
fi

if [[ "${MCP_CODE_EXPECTED}" == "true" ]] && command -v "${MCP_CODE_BINARY}" >/dev/null; then
	echo "[dsk-clubcraft] the editor carries the server"
	grep -rqs "\"${MCP_SERVER_NAME}\"" \
		"${MCP_USER_HOME}/.config/Code - OSS/User/mcp.json" \
		"${MCP_USER_HOME}/.config/Code/User/mcp.json" \
		"${MCP_USER_HOME}/.config/VSCodium/User/mcp.json"
fi

echo "[dsk-clubcraft] OK"
