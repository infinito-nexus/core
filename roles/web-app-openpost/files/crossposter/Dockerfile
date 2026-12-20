ARG CROSSPOSTER_BASE_IMAGE
ARG CROSSPOSTER_BASE_VERSION
FROM ${CROSSPOSTER_BASE_IMAGE}:${CROSSPOSTER_BASE_VERSION}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

ARG CROSSPOSTER_USER
ARG CROSSPOSTER_UID
ARG CROSSPOSTER_GID
RUN groupadd --system --gid "${CROSSPOSTER_GID}" "${CROSSPOSTER_USER}" \
 && useradd --system --uid "${CROSSPOSTER_UID}" --gid "${CROSSPOSTER_GID}" --home-dir /app --shell /usr/sbin/nologin "${CROSSPOSTER_USER}"

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY crossposter ./crossposter

USER ${CROSSPOSTER_UID}:${CROSSPOSTER_GID}

HEALTHCHECK --interval=2m --timeout=5s --retries=3 --start-period=10m --start-interval=5s \
    CMD ["python", "-m", "crossposter", "health", "--config", "/config/crossposter.json"]

CMD ["python", "-m", "crossposter", "run", "--config", "/config/crossposter.json"]
