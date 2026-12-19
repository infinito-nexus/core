#!/usr/bin/env bash
# Build the System One server for one flavor. Every input is a Dockerfile ARG,
# which docker exposes to this RUN as an environment variable.
#
# Param: S1_FLAVOR            laya | torch | onnx
# Param: S1_GPU               'true' when the deploy resolved a usable GPU
# Param: S1_LAYA_CHECKPOINTS  comma list of HuggingFace repo ids (laya only)
# Param: S1_JEFF_REPOSITORY   git url of the jeff server (torch, onnx)
# Param: S1_JEFF_REF          commit the jeff install is pinned to
# Param: S1_JEFF_MODEL_REPO   HuggingFace repo id of the jeff checkpoint
# Param: S1_JEFF_IMAGE_MODEL_PATH  where that checkpoint lands in the image
# Param: HF_HOME              HuggingFace cache the laya checkpoints land in (ENV from S1_HF_HOME)
set -euo pipefail

HF_DOWNLOAD_ATTEMPTS=5
HF_DOWNLOAD_BACKOFF_SECONDS=30

hf_download() {
	local attempt
	for attempt in $(seq 1 "${HF_DOWNLOAD_ATTEMPTS}"); do
		if hf download "$@"; then
			return 0
		fi
		echo "hf download $1 failed (attempt ${attempt}/${HF_DOWNLOAD_ATTEMPTS})" >&2
		if [ "${attempt}" -lt "${HF_DOWNLOAD_ATTEMPTS}" ]; then
			sleep $((attempt * HF_DOWNLOAD_BACKOFF_SECONDS))
		fi
	done
	return 1
}

APT_LISTS=/tmp/apt-lists
APT_OPTS="-o Acquire::Retries=3 -o Dir::State::Lists=${APT_LISTS}"
mkdir -p "${APT_LISTS}/partial"
# shellcheck disable=SC2086
apt-get $APT_OPTS update
# shellcheck disable=SC2086
apt-get $APT_OPTS install -y --no-install-recommends git
rm -rf "${APT_LISTS}"

requirements=/opt/s1/requirements/base.txt

if [ "${S1_GPU}" = "true" ]; then
	pip install --no-cache-dir -c "${requirements}" torch
	laya_extras="serve,fast"
else
	pip install --no-cache-dir -c "${requirements}" --index-url https://download.pytorch.org/whl/cpu torch
	laya_extras="serve"
fi

if [ "${S1_FLAVOR}" = "laya" ]; then
	pip install --no-cache-dir "laya[${laya_extras}]" huggingface_hub -r "${requirements}" -r /opt/s1/requirements/laya.txt
	IFS=',' read -ra checkpoints <<<"${S1_LAYA_CHECKPOINTS}"
	for checkpoint in "${checkpoints[@]}"; do
		hf_download "${checkpoint}"
	done
	exit 0
fi

extra=""
if [ "${S1_FLAVOR}" = "onnx" ]; then
	extra="[onnx]"
fi

pip install --no-cache-dir "jeff${extra} @ git+${S1_JEFF_REPOSITORY}@${S1_JEFF_REF}" huggingface_hub -r "${requirements}"
hf_download "${S1_JEFF_MODEL_REPO}" --local-dir "${S1_JEFF_IMAGE_MODEL_PATH}"

if [ "${S1_FLAVOR}" = "onnx" ]; then
	python -c "from jeff.backends.onnx_export import export_encoder; export_encoder('${S1_JEFF_IMAGE_MODEL_PATH}', int8=True)"
fi

chmod -R a+rX "${S1_JEFF_IMAGE_MODEL_PATH}"
