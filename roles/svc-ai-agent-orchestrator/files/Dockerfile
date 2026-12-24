ARG AGENT_ORCHESTRATOR_BASE_IMAGE
ARG AGENT_ORCHESTRATOR_BASE_VERSION
FROM ${AGENT_ORCHESTRATOR_BASE_IMAGE}:${AGENT_ORCHESTRATOR_BASE_VERSION}

WORKDIR /opt/orchestrator
COPY requirements.txt /opt/orchestrator/requirements.txt
RUN pip install --no-cache-dir -r /opt/orchestrator/requirements.txt

COPY measured_load.py server.py /opt/orchestrator/
COPY utils /opt/orchestrator/utils
COPY agents /opt/orchestrator/agents
COPY roles /opt/orchestrator/roles

ARG AGENT_ORCHESTRATOR_USER
ARG AGENT_ORCHESTRATOR_UID
ARG AGENT_ORCHESTRATOR_GID
RUN adduser --system --no-create-home --disabled-login --uid "${AGENT_ORCHESTRATOR_UID}" --gid "${AGENT_ORCHESTRATOR_GID}" "${AGENT_ORCHESTRATOR_USER}"
USER ${AGENT_ORCHESTRATOR_UID}:${AGENT_ORCHESTRATOR_GID}

ENTRYPOINT ["python3", "/opt/orchestrator/server.py"]
