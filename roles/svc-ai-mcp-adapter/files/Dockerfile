# Self-built MCP adapter image.
#
# Deliberately stdlib-only: the served surface is three JSON-RPC methods, and
# a dependency-free image has no transitive supply chain to audit per release.
ARG MCP_ADAPTER_BASE_IMAGE
ARG MCP_ADAPTER_BASE_VERSION
FROM ${MCP_ADAPTER_BASE_IMAGE}:${MCP_ADAPTER_BASE_VERSION}

WORKDIR /opt/adapter
COPY auth.py firewall.py mcp_upstream.py oidc.py policy.py passthrough.py server.py sse.py /opt/adapter/

ARG MCP_ADAPTER_USER
ARG MCP_ADAPTER_UID
ARG MCP_ADAPTER_GID
RUN groupadd --system --gid "${MCP_ADAPTER_GID}" "${MCP_ADAPTER_USER}" \
 && useradd --system --uid "${MCP_ADAPTER_UID}" --gid "${MCP_ADAPTER_GID}" --no-create-home --shell /usr/sbin/nologin "${MCP_ADAPTER_USER}"
USER ${MCP_ADAPTER_UID}:${MCP_ADAPTER_GID}

ENTRYPOINT ["python3", "/opt/adapter/server.py"]
