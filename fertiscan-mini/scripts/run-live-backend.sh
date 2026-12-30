# prepares and starts FertiScan’s backend in live mode
# run with `bash fertiscan-mini/scripts/run-live-backend.sh` from the root of the repository

#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
backend_dir="$(cd -- "$script_dir/../backend" && pwd)"
layout_model_dir="${MINICPM_OCR_LAYOUT_MODEL_DIR:-$HOME/models/PP-DocLayoutV4_infer}"

paddle_ocr_mode="${PADDLE_OCR_MODE:-live}"
paddle_ocr_device="${PADDLE_OCR_DEVICE:-gpu:0}"
paddle_ocr_mode="${paddle_ocr_mode,,}"
paddle_ocr_device="${paddle_ocr_device,,}"
paddle_gpu_index_url="${PADDLE_GPU_INDEX_URL:-https://www.paddlepaddle.org.cn/packages/stable/cu126/}"

# [MiniCPM] check if the layout model directory exists 
if [[ ! -d "$layout_model_dir" ]]; then
  printf 'PP-DocLayoutV4 model directory not found: %s\n' "$layout_model_dir" >&2
  exit 1
fi

cd "$backend_dir"
if [[ "$paddle_ocr_mode" == "live" && "$paddle_ocr_device" == gpu:* ]]; then
  uv sync --dev --extra minicpm --extra paddleocr --no-install-package paddlepaddle

# dependency set up for cpu or mock mode
else
  uv sync --dev --extra minicpm --extra paddleocr
fi

# prepares a CUDA-capable PaddlePaddle environment, validates it, 
# and verifies that OCR libraries import before starting FastAPI.
if [[ "$paddle_ocr_mode" == "live" && "$paddle_ocr_device" == gpu:* ]]; then
  python_path="$(uv run --dev --extra minicpm --extra paddleocr --no-sync \
    python -c 'import sys; print(sys.executable)')"
  if uv pip show --python "$python_path" paddlepaddle >/dev/null 2>&1; then
    uv pip uninstall --python "$python_path" paddlepaddle
  fi
  if ! "$python_path" -c \
    'import paddle; raise SystemExit(0 if paddle.is_compiled_with_cuda() else 1)' \
    >/dev/null 2>&1; then
    uv pip install --python "$python_path" paddlepaddle-gpu \
      --index "$paddle_gpu_index_url"
  fi
  "$python_path" -c \
    'import paddle; assert paddle.is_compiled_with_cuda(), "Paddle GPU runtime is unavailable"'
fi

uv run --dev --extra minicpm --extra paddleocr --no-sync python -c \
  'import cv2; import paddle; import paddleocr; from paddlex import create_model; print("OpenCV", cv2.__version__); print("Paddle CUDA", paddle.is_compiled_with_cuda()); print("PaddleOCR import OK")'

export MINICPM_OCR_MODE=live
export MINICPM_OCR_SERVER_URL="${MINICPM_OCR_SERVER_URL:-http://127.0.0.1:18499}"
export MINICPM_OCR_MODEL_NAME="${MINICPM_OCR_MODEL_NAME:-minicpm-ocr}"
export MINICPM_OCR_LAYOUT_MODEL_DIR="$layout_model_dir"
export MINICPM_OCR_LAYOUT_DEVICE="${MINICPM_OCR_LAYOUT_DEVICE:-cpu}"
export MINICPM_OCR_REQUEST_TIMEOUT_SECONDS="${MINICPM_OCR_REQUEST_TIMEOUT_SECONDS:-300}"
export PADDLE_OCR_MODE="$paddle_ocr_mode"
export PADDLE_OCR_DEVICE="$paddle_ocr_device"

exec uv run --dev --extra minicpm --extra paddleocr --no-sync uvicorn app.main:app \
  --host 127.0.0.1 \
  --port 8001
