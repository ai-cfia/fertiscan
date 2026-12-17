#!/usr/bin/env bash
set -euo pipefail

vllm_root="${MINICPM_VLLM_ROOT:-$HOME/MiniCPM-OCR}"
model_dir="${MINICPM_MODEL_DIR:-$HOME/models/MiniCPM-OCR-1.0}"
vllm_bin="$vllm_root/.venv-vllm/bin/vllm"
python_bin="$vllm_root/.venv-vllm/bin/python"

if [[ ! -x "$vllm_bin" || ! -x "$python_bin" ]]; then
  printf 'MiniCPM vLLM environment not found under %s\n' "$vllm_root" >&2
  exit 1
fi
if [[ ! -d "$model_dir" ]]; then
  printf 'MiniCPM recognition model directory not found: %s\n' "$model_dir" >&2
  exit 1
fi

export CC=gcc
export CXX=g++
export CUDA_HOME="$("$python_bin" -c \
  'import sysconfig; print(sysconfig.get_path("purelib") + "/nvidia/cu13")')"
if [[ ! -d "$CUDA_HOME" ]]; then
  printf 'CUDA libraries not found at %s\n' "$CUDA_HOME" >&2
  exit 1
fi
export PATH="$CUDA_HOME/bin:$PATH"

cd "$vllm_root"
exec "$vllm_bin" serve "$model_dir" \
  --served-model-name minicpm-ocr \
  --host 127.0.0.1 \
  --port 18499 \
  --max-model-len "${MINICPM_MAX_MODEL_LEN:-16384}" \
  --max-num-batched-tokens "${MINICPM_MAX_BATCHED_TOKENS:-16384}" \
  --max-num-seqs "${MINICPM_MAX_SEQS:-1}" \
  --limit-mm-per-prompt '{"image":36,"video":0}' \
  --attention-backend FLASH_ATTN \
  --mm-encoder-attn-backend FLASH_ATTN \
  --mm-processor-kwargs '{"downsample_mode":"4x"}' \
  --gpu-memory-utilization "${MINICPM_GPU_MEMORY_UTILIZATION:-0.65}" \
  --trust-request-mm-kwargs \
  --default-chat-template-kwargs '{"enable_thinking":false}'
