# FertiScan Mini

A small web application for reading fertilizer-label images with OCR. It
provides an independent React frontend and FastAPI backend, with mock OCR
available for development and optional PaddleOCR and MiniCPM-OCR integrations.

## Features

- Upload JPEG, PNG, or WebP images up to 10 MB.
- Select an OCR engine and view recognized text.
- View recognized label text grouped into regulation-related topics.
- Display OCR text regions and bounding boxes when provided by the engine.
- Switch between readable text and the raw MiniCPM SDK response.
- Run the frontend in English or French.

The regulation-related section groups OCR lines by topic for convenience; it
does not extract verified structured fields or assess regulatory compliance.
Translation of recognized text is also outside the current scope.

## Architecture

```text
Browser
  └── React frontend (Vite)
        └── FastAPI backend
              ├── Mock OCR responses
              ├── PaddleOCR recognition pipeline (optional, local)
              └── MiniCPM-OCR SDK and layout model
                    └── vLLM recognition service (optional)
```

The browser sends images to the backend; it does not call an OCR model directly.
PaddleOCR runs locally in the backend and returns recognized text and regions.
MiniCPM's SDK handles layout detection, region cropping, and result assembly.
Each engine maps its results to the same API response shape.

## Requirements

- Node.js and npm for the frontend.
- Python 3.12 and [uv](https://docs.astral.sh/uv/) for the backend.
- For live MiniCPM OCR: a compatible vLLM environment, model weights, layout
  model files, and a supported GPU runtime.
- For live PaddleOCR: install its optional backend extra; CPU inference works
  with the default runtime, while GPU inference needs a matching Paddle GPU
  runtime and CUDA libraries.
- The regular OpenCV wheel used by the backend requires `libGL.so.1` (Ubuntu
  package `libgl1`).

## Development setup

Start the backend in mock mode:

```bash
cd backend
uv sync --dev
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

In another terminal, start the frontend:

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL printed in the terminal (usually
<http://localhost:5173>). The Vite development server proxies `/api` requests to
the backend at `127.0.0.1:8001`. The backend defaults to mock mode, so OCR
requests return sample results without contacting a model service.

The backend API documentation is available at <http://127.0.0.1:8001/docs>.

## Optional: PaddleOCR live mode

PaddleOCR runs the general image OCR pipeline locally in the backend. Install
the optional dependencies and start live mode:

```bash
cd backend
uv sync --dev --extra paddleocr
PADDLE_OCR_MODE=live uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

The first live request downloads PaddleOCR's default OCR models if they are not
already cached. Use `PADDLE_OCR_DEVICE=cpu` for CPU inference (the default).
For a compatible GPU runtime, set `PADDLE_OCR_DEVICE=gpu:0`.

The `paddleocr` extra installs the CPU PaddlePaddle runtime. For GPU inference,
replace it with a Paddle GPU wheel matched to the host's CUDA version. For
example, on a host configured for CUDA 12.6:

```bash
uv run --extra paddleocr --no-sync python -m pip uninstall -y paddlepaddle
uv run --extra paddleocr --no-sync python -m pip install paddlepaddle-gpu \
  -i https://www.paddlepaddle.org.cn/packages/stable/cu126/
```

GPU runtime installation is platform-specific; follow the
[PaddlePaddle installation guide](https://www.paddlepaddle.org.cn/install/quick)
for other CUDA versions and platforms. Do not install Paddle's GPU wheel into
the MiniCPM/vLLM environment.

Relevant settings:

| Variable | Purpose | Default |
|---|---|---|
| `PADDLE_OCR_MODE` | Select `mock` or `live` mode | `mock` |
| `PADDLE_OCR_DEVICE` | Paddle device (`cpu` or `gpu:<index>`) | `cpu` |

## Optional: MiniCPM-OCR live mode

Live mode uses two services:

1. **vLLM** serves the MiniCPM-OCR recognition model.
2. **The MiniCPM-OCR SDK** runs with the backend, detects layout, crops regions,
   calls vLLM, and assembles the page result.

Keep the vLLM and backend Python environments separate. Prepare a vLLM
environment and model weights using the
[MiniCPM-OCR deployment guide](https://github.com/OpenBMB/MiniCPM-OCR/blob/main/docs/minicpm_ocr_tutorial_en.md).
The `scripts/run-vllm.sh` launcher expects the vLLM checkout and weights at
these defaults:

- `$HOME/MiniCPM-OCR`, containing `.venv-vllm`
- `$HOME/models/MiniCPM-OCR-1.0`

Override those paths with `MINICPM_VLLM_ROOT` and `MINICPM_MODEL_DIR`. Start the
service from the project root:

```bash
bash scripts/run-vllm.sh
```

Prepare the PP-DocLayoutV4 layout model for the backend. The following commands
install the optional backend dependencies and download the layout files if
needed:

```bash
cd backend
uv sync --dev --extra minicpm
uv run --extra minicpm --no-sync python -c \
  'from pathlib import Path; from minicpmvocr.layouts.download import ensure_layout_model; print(ensure_layout_model(Path.home() / "models/PP-DocLayoutV4_infer"))'
```

The backend launcher expects the layout model at
`$HOME/models/PP-DocLayoutV4_infer` by default. Override it with
`MINICPM_OCR_LAYOUT_MODEL_DIR`. In a separate terminal, from the project root,
start the live backend:

```bash
bash scripts/run-live-backend.sh
```

The launcher enables both MiniCPM and PaddleOCR live modes. PaddleOCR defaults
to `gpu:0` and installs the CUDA 12.6 Paddle runtime. Set
`PADDLE_OCR_DEVICE=cpu` to try CPU inference instead. Override
`PADDLE_GPU_INDEX_URL` if the host uses a different CUDA-compatible Paddle
wheel index. PaddleOCR models are downloaded on their first live request.

The launcher sets live mode and defaults the vLLM URL to
`http://127.0.0.1:18499`. If vLLM is on another host, set
`MINICPM_OCR_SERVER_URL` to an approved private endpoint before starting the
backend. Do not expose the model service publicly or put its credentials in
frontend configuration. The backend checks the vLLM `/v1/models` endpoint.
When the server or configured model is unavailable, MiniCPM is reported as
Mock; OCR requests return the sample result with a warning explaining why.

Relevant backend settings:

| Variable | Purpose | Default |
|---|---|---|
| `MINICPM_OCR_MODE` | Select `mock` or `live` mode | `mock` |
| `MINICPM_OCR_SERVER_URL` | vLLM service URL | unset |
| `MINICPM_OCR_MODEL_NAME` | Model name served by vLLM | `minicpm-ocr` |
| `MINICPM_OCR_API_KEY` | Optional vLLM API key | unset |
| `MINICPM_OCR_LAYOUT_MODEL_DIR` | PP-DocLayoutV4 directory | unset |
| `MINICPM_OCR_LAYOUT_DEVICE` | Device for layout detection | `cpu` |
| `MINICPM_OCR_REQUEST_TIMEOUT_SECONDS` | SDK request timeout | `300` |

These settings are read from the backend process environment. The example
values in `backend/.env.example` are for reference; the application does not
automatically load that file.

## API

- `GET /health` — report backend availability.
- `GET /engines` — list supported engines and their modes.
- `POST /ocr` — accept an image and engine selection as multipart form data.

OCR results include the engine, mode, recognized text, processing time, optional
bounding boxes, and—when live MiniCPM is selected—the raw SDK page response.
If live MiniCPM is unavailable, the API returns the mock result and includes a
warning so the UI can show both the error and sample output.
Bounding-box coordinates are normalized to percentages of the processed image.
The frontend uses these coordinates to draw and navigate between text regions.

## Tests and checks

Run backend tests and lint:

```bash
cd backend
uv run pytest
uv run ruff check .
```

Check and build the frontend:

```bash
cd frontend
npm test
npm run typecheck
npm run build
```
