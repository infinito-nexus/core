ARG AGENT_BROKER_BASE_IMAGE
ARG AGENT_BROKER_BASE_VERSION
FROM ${AGENT_BROKER_BASE_IMAGE}:${AGENT_BROKER_BASE_VERSION}

WORKDIR /opt/broker
COPY access.py agents.py engine.py pod_agents.py pods.py server.py swarm.py /opt/broker/
COPY steps /opt/broker/steps
COPY utils /opt/broker/utils

ARG AGENT_BROKER_USER
ARG AGENT_BROKER_UID
ARG AGENT_BROKER_GID
RUN groupadd --system --gid "${AGENT_BROKER_GID}" "${AGENT_BROKER_USER}" \
 && useradd --system --uid "${AGENT_BROKER_UID}" --gid "${AGENT_BROKER_GID}" --no-create-home --shell /usr/sbin/nologin "${AGENT_BROKER_USER}"
USER ${AGENT_BROKER_UID}:${AGENT_BROKER_GID}

ENTRYPOINT ["python3", "/opt/broker/server.py"]
