ARG S1_BASE_IMAGE
ARG S1_BASE_VERSION
FROM ${S1_BASE_IMAGE}:${S1_BASE_VERSION}

ARG S1_UID
ARG S1_HF_HOME
ARG S1_FLAVOR
ARG S1_GPU
ARG S1_LAYA_CHECKPOINTS
ARG S1_JEFF_REPOSITORY
ARG S1_JEFF_REF
ARG S1_JEFF_MODEL_REPO
ARG S1_JEFF_MODEL_PATH
ARG S1_JEFF_IMAGE_MODEL_PATH

ENV HF_HOME=${S1_HF_HOME}

RUN groupadd --system --gid "${S1_UID}" s1 \
 && useradd --system --uid "${S1_UID}" --gid s1 --create-home --shell /usr/sbin/nologin s1

COPY build.sh entrypoint.sh /usr/local/bin/
COPY requirements.txt /opt/s1/requirements.txt

RUN bash /usr/local/bin/build.sh \
 && mkdir -p "${HF_HOME}" \
 && chown -R s1:s1 "${HF_HOME}"

ENV S1_FLAVOR=${S1_FLAVOR}
ENV S1_JEFF_MODEL_PATH=${S1_JEFF_MODEL_PATH}
ENV S1_JEFF_IMAGE_MODEL_PATH=${S1_JEFF_IMAGE_MODEL_PATH}
ENV OTEL_PYTHON_LOGGER_PROVIDER=default_logger_provider

USER s1

ENTRYPOINT ["bash", "/usr/local/bin/entrypoint.sh"]
