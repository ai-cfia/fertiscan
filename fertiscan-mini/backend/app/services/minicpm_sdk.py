"""Runs the MiniCPM SDK on an uploaded image and reads its page result."""

import importlib
import json
import mimetypes
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.schemas import OcrResponse
from app.services.minicpm_response import (
    MiniCpmOcrResponseError,
    map_minicpm_page_response,
)
from app.settings import MiniCpmSettings

_LAYOUT_MODEL_FILES = ("inference.pdiparams", "inference.json", "inference.yml")
_SERVER_CHECK_TIMEOUT_SECONDS = 2
_SDK_READY_TIMEOUT_SECONDS = 5


class MiniCpmSdkUnavailableError(RuntimeError):
    pass


class MiniCpmServerUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class _SdkApi:
    config_path: str
    load_config: Callable[..., object]
    pipelined_run: Callable[[object], object]


def _load_sdk() -> _SdkApi:
    """Load the MiniCPM SDK entry points required by the OCR runner."""
    try:
        sdk_module = importlib.import_module("minicpmvocr")
    except ImportError as error:
        raise MiniCpmSdkUnavailableError(
            "The MiniCPM OCR SDK or one of its dependencies is unavailable. "
            "Install the backend's minicpm extra before enabling live OCR."
        ) from error

    load_config = getattr(sdk_module, "load_config", None)
    pipelined_run = getattr(sdk_module, "pipelined_run", None)
    if not callable(load_config) or not callable(pipelined_run):
        raise MiniCpmSdkUnavailableError(
            "The installed MiniCPM OCR SDK does not expose its expected API."
        )

    config_path = files("minicpmvocr").joinpath("configs/minicpmvocr.yaml")

    return _SdkApi(
        config_path=str(config_path),
        load_config=load_config,
        pipelined_run=pipelined_run,
    )


def _layout_model_is_ready(directory: Path) -> bool:
    """Check that the configured layout model files are present and complete."""
    # The SDK downloads PP-DocLayoutV4 when any required model file is missing.
    return not (directory / ".minicpmvocr-installing").exists() and all(
        (directory / name).is_file() and (directory / name).stat().st_size > 0
        for name in _LAYOUT_MODEL_FILES
    )


def minicpm_unavailable_reason(settings: MiniCpmSettings) -> str | None:
    """Report why configured live MiniCPM OCR cannot currently run."""
    if settings.mode != "live":
        return None
    if not settings.server_url:
        return (
            "MiniCPM vLLM is not configured. Start the vLLM server and set "
            "MINICPM_OCR_SERVER_URL; mock results are shown instead."
        )
    if not settings.layout_model_dir:
        return (
            "The MiniCPM layout model is not configured; mock results are "
            "shown instead."
        )

    layout_model_dir = Path(settings.layout_model_dir)
    if not layout_model_dir.is_dir() or not _layout_model_is_ready(layout_model_dir):
        return (
            "The MiniCPM layout model is missing or incomplete; mock results "
            "are shown instead."
        )

    headers = {}
    if settings.api_key:
        headers["Authorization"] = f"Bearer {settings.api_key}"
    request = Request(
        f"{settings.server_url.rstrip('/')}/v1/models",
        headers=headers,
    )
    try:
        with urlopen(request, timeout=_SERVER_CHECK_TIMEOUT_SECONDS) as response:
            model_list = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        return (
            f"MiniCPM vLLM readiness check failed with HTTP {error.code}; "
            "mock results are shown instead."
        )
    except (URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        return (
            "MiniCPM vLLM is not reachable. Start the vLLM server to use live "
            "OCR; mock results are shown instead."
        )

    models = model_list.get("data") if isinstance(model_list, dict) else None
    model_names = {
        item.get("id")
        for item in models
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    } if isinstance(models, list) else set()
    if settings.model_name not in model_names:
        return (
            f"MiniCPM vLLM is reachable, but model '{settings.model_name}' is "
            "not served; mock results are shown instead."
        )
    return None


def run_minicpm_ocr(
    image_content: bytes,
    content_type: str,
    settings: MiniCpmSettings,
) -> OcrResponse:
    """Run SDK layout and recognition for one image, then map its page result."""
    unavailable_reason = minicpm_unavailable_reason(settings)
    if unavailable_reason is not None:
        raise MiniCpmServerUnavailableError(unavailable_reason)

    layout_model_dir = Path(settings.layout_model_dir or "")

    suffix = mimetypes.guess_extension(content_type)
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        raise ValueError("Unsupported image content type for MiniCPM OCR.")

    sdk = _load_sdk()
    started_at = perf_counter()
    with tempfile.TemporaryDirectory(prefix="fertiscan-mini-ocr-") as temp_dir:
        work_dir = Path(temp_dir)
        input_path = work_dir / f"upload{suffix}"
        input_path.write_bytes(image_content)

        config = sdk.load_config(
            sdk.config_path,
            overrides={
                "input": {"file_path": str(input_path)},
                "engine": {
                    "type": "vllm",
                    "server_url": settings.server_url,
                    "model_name": settings.model_name,
                    "api_key": settings.api_key or "",
                    "request_timeout_sec": settings.request_timeout_seconds,
                    "request_ready_timeout_sec": min(
                        settings.request_timeout_seconds,
                        _SDK_READY_TIMEOUT_SECONDS,
                    ),
                    "startup_timeout_sec": _SDK_READY_TIMEOUT_SECONDS,
                    "request_retry_interval_sec": 1,
                },
                "layout": {
                    "model_dir": str(layout_model_dir),
                    "device": settings.layout_device,
                },
                "upright": {"enabled": False},
                "pipeline": {
                    "max_workers": 1,
                    "page_workers": 1,
                    "image_document_scope": "file",
                },
                "run": {"run_root": str(work_dir / "runs")},
            },
        )
        if not isinstance(config, dict):
            raise MiniCpmOcrResponseError(
                "The MiniCPM OCR SDK returned an invalid run configuration."
            )

        sdk.pipelined_run(config)

        metadata = config.get("_meta")
        if not isinstance(metadata, Mapping):
            raise MiniCpmOcrResponseError(
                "The MiniCPM OCR SDK did not report its result directory."
            )
        run_dir_value = metadata.get("run_dir")
        if not isinstance(run_dir_value, (str, Path)):
            raise MiniCpmOcrResponseError(
                "The MiniCPM OCR SDK did not report its run directory."
            )

        page_files = sorted((Path(run_dir_value) / "pages_json").glob("*.json"))
        if len(page_files) != 1:
            raise MiniCpmOcrResponseError(
                "Expected one page response from the uploaded image."
            )

        try:
            page_response = json.loads(page_files[0].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise MiniCpmOcrResponseError(
                "Could not read the MiniCPM OCR SDK page response."
            ) from error
        if not isinstance(page_response, dict):
            raise MiniCpmOcrResponseError(
                "The MiniCPM OCR SDK returned an invalid page response."
            )

        processing_time_ms = int((perf_counter() - started_at) * 1000)
        return map_minicpm_page_response(page_response, processing_time_ms)
