ARG ASSISTANT_IMAGE
ARG ASSISTANT_VERSION
FROM ${ASSISTANT_IMAGE}:${ASSISTANT_VERSION}

ARG ASSISTANT_PORT

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY python/assistant /app/assistant
COPY python/utils /app/utils

ENV PYTHONPATH=/app

ARG ASSISTANT_USER
ARG ASSISTANT_UID
ARG ASSISTANT_GID
RUN adduser --system --no-create-home --disabled-login --uid "${ASSISTANT_UID}" --gid "${ASSISTANT_GID}" "${ASSISTANT_USER}"
USER ${ASSISTANT_UID}:${ASSISTANT_GID}

ENV ASSISTANT_HOST=0.0.0.0
EXPOSE ${ASSISTANT_PORT}
CMD ["sh", "-c", "exec uvicorn assistant.asgi:app --host \"${ASSISTANT_HOST}\" --port \"${ASSISTANT_PORT}\" --no-access-log"]
