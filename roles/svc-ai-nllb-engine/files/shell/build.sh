#!/usr/bin/env bash
# Install the runtime of the NLLB-200 inference server. Every input is a
# Dockerfile ARG, which docker exposes to this RUN as an environment variable.
#
# Param: NLLB_GPU               'true' when the deploy resolved a usable GPU
# Param: TORCH_VERSION          the torch release every AI image installs (AI_TORCH_VERSION)
# Param: TRANSFORMERS_VERSION   the transformers release (NLLB_TRANSFORMERS_VERSION)
# Param: SENTENCEPIECE_VERSION  the sentencepiece release (NLLB_SENTENCEPIECE_VERSION)
# Param: FASTAPI_VERSION        the fastapi release (NLLB_FASTAPI_VERSION)
# Param: UVICORN_VERSION        the uvicorn release (NLLB_UVICORN_VERSION)
set -euo pipefail

TORCH="torch==${TORCH_VERSION:?TORCH_VERSION is the build arg AI_TORCH_VERSION}"
RUNTIME=(
	"transformers==${TRANSFORMERS_VERSION:?TRANSFORMERS_VERSION is the build arg NLLB_TRANSFORMERS_VERSION}"
	"sentencepiece==${SENTENCEPIECE_VERSION:?SENTENCEPIECE_VERSION is the build arg NLLB_SENTENCEPIECE_VERSION}"
	"fastapi==${FASTAPI_VERSION:?FASTAPI_VERSION is the build arg NLLB_FASTAPI_VERSION}"
	"uvicorn[standard]==${UVICORN_VERSION:?UVICORN_VERSION is the build arg NLLB_UVICORN_VERSION}"
)

if [ "${NLLB_GPU}" = "true" ]; then
	pip install --no-cache-dir "${TORCH}"
else
	pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "${TORCH}"
fi

pip install --no-cache-dir "${RUNTIME[@]}"
