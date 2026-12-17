#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
backend_dir="$(cd -- "$script_dir/../backend" && pwd)"
layout_model_dir="${MINICPM_OCR_LAYOUT_MODEL_DIR:-$HOME/models/PP-DocLayoutV4_infer}"

if [[ ! -d "$layout_model_dir" ]]; then
  printf 'PP-DocLayoutV4 model directory not found: %s\n' "$layout_model_dir" >&2
  exit 1
fi

cd "$backend_dir"
uv sync --dev --extra minicpm
uv run --dev --extra minicpm --no-sync python -c \
  'import cv2; from paddlex import create_model; print("OpenCV", cv2.__version__); print("PaddleX import OK")'

export MINICPM_OCR_MODE=live
export MINICPM_OCR_SERVER_URL="${MINICPM_OCR_SERVER_URL:-http://127.0.0.1:18499}"
export MINICPM_OCR_MODEL_NAME="${MINICPM_OCR_MODEL_NAME:-minicpm-ocr}"
export MINICPM_OCR_LAYOUT_MODEL_DIR="$layout_model_dir"
export MINICPM_OCR_LAYOUT_DEVICE="${MINICPM_OCR_LAYOUT_DEVICE:-cpu}"
export MINICPM_OCR_REQUEST_TIMEOUT_SECONDS="${MINICPM_OCR_REQUEST_TIMEOUT_SECONDS:-300}"

exec uv run --dev --extra minicpm --no-sync uvicorn app.main:app \
  --host 127.0.0.1 \
  --port 8001
