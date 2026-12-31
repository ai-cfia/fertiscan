"""Runs PaddleOCR on an uploaded image."""

import importlib
import mimetypes
import tempfile
from collections.abc import Iterable
from pathlib import Path
from threading import RLock
from time import perf_counter
from typing import Protocol

from app.schemas import OcrResponse
from app.services.paddleocr_response import map_paddleocr_result
from app.settings import PaddleOcrSettings


class PaddleOcrUnavailableError(RuntimeError):
    pass


class _PaddleOcrModel(Protocol):
    def predict(self, input: str) -> Iterable[object]: ...


_MODEL_LOCK = RLock()
_MODELS: dict[str, _PaddleOcrModel] = {}


def _load_model(device: str) -> _PaddleOcrModel:
    """Load and cache one PaddleOCR instance per configured device."""
    with _MODEL_LOCK:
        if device in _MODELS:
            return _MODELS[device]

        try:
            paddleocr_module = importlib.import_module("paddleocr")
        except (ImportError, OSError) as error:
            raise PaddleOcrUnavailableError(
                "PaddleOCR dependencies are unavailable. Install the backend's "
                "paddleocr extra before enabling live OCR."
            ) from error

        paddleocr_class = getattr(paddleocr_module, "PaddleOCR", None)
        if not callable(paddleocr_class):
            raise PaddleOcrUnavailableError(
                "The installed PaddleOCR package does not expose PaddleOCR."
            )

        model = paddleocr_class(
            engine="paddle",
            device=device,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        _MODELS[device] = model
        return model


def run_paddle_ocr(
    image_content: bytes,
    content_type: str,
    settings: PaddleOcrSettings,
) -> OcrResponse:
    """Run PaddleOCR and map its prediction to the shared OCR response."""
    if settings.mode != "live":
        raise PaddleOcrUnavailableError("PaddleOCR is not configured for live mode.")

    suffix = mimetypes.guess_extension(content_type)
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise ValueError("Unsupported image content type for PaddleOCR.")

    try:
        from PIL import Image
    except ImportError as error:
        raise PaddleOcrUnavailableError(
            "Pillow is unavailable. Install the backend's paddleocr extra."
        ) from error

    started_at = perf_counter()
    with tempfile.TemporaryDirectory(prefix="fertiscan-mini-paddleocr-") as temp_dir:
        input_path = Path(temp_dir) / f"upload{suffix}"
        input_path.write_bytes(image_content)

        try:
            with Image.open(input_path) as image:
                image_width, image_height = image.size
        except OSError as error:
            raise ValueError(
                "PaddleOCR could not decode the uploaded image."
            ) from error

        with _MODEL_LOCK:
            model = _load_model(settings.device)
            predictions = list(model.predict(str(input_path)))

        if len(predictions) != 1:
            raise ValueError("PaddleOCR must return exactly one image result.")

        processing_time_ms = int((perf_counter() - started_at) * 1000)
        return map_paddleocr_result(
            predictions[0],
            image_width=image_width,
            image_height=image_height,
            processing_time_ms=processing_time_ms,
        )
