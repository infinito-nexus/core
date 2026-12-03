ARG AGENT_BROKER_BASE_IMAGE
ARG AGENT_BROKER_BASE_VERSION
FROM ${AGENT_BROKER_BASE_IMAGE}:${AGENT_BROKER_BASE_VERSION}

WORKDIR /opt/broker
COPY agents.py engine.py identity.py oidc.py server.py swarm.py /opt/broker/

RUN adduser --system --no-create-home --disabled-login broker
USER broker

ENTRYPOINT ["python3", "/opt/broker/server.py"]
