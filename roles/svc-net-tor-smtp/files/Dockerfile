ARG PY_BASE
FROM ${PY_BASE}

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY tor_smtp_gateway.py /usr/local/bin/tor_smtp_gateway.py

ARG TOR_SMTP_USER
ARG TOR_SMTP_UID
ARG TOR_SMTP_GID
RUN groupadd --system --gid "${TOR_SMTP_GID}" "${TOR_SMTP_USER}" \
 && useradd --system --uid "${TOR_SMTP_UID}" --gid "${TOR_SMTP_GID}" --no-create-home --shell /usr/sbin/nologin "${TOR_SMTP_USER}"
USER ${TOR_SMTP_UID}:${TOR_SMTP_GID}

ENTRYPOINT ["python", "/usr/local/bin/tor_smtp_gateway.py"]
