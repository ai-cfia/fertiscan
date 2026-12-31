"""Loads and validates OCR engine settings from environment variables."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class PaddleOcrSettings:
    mode: Literal["mock", "live"] = "mock"
    device: str = "cpu"

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str] | None = None,
    ) -> "PaddleOcrSettings":
        """Create validated PaddleOCR settings from the process environment."""
        values = os.environ if environment is None else environment
        mode = values.get("PADDLE_OCR_MODE", "mock").strip().lower()
        if mode not in {"mock", "live"}:
            raise ValueError("PADDLE_OCR_MODE must be 'mock' or 'live'.")

        device = values.get("PADDLE_OCR_DEVICE", "cpu").strip().lower()
        if not re.fullmatch(r"(cpu|gpu:\d+)", device):
            raise ValueError("PADDLE_OCR_DEVICE must be 'cpu' or 'gpu:<index>'.")

        return cls(mode=mode, device=device)


@dataclass(frozen=True)
class MiniCpmSettings:
    mode: Literal["mock", "live"] = "mock"
    server_url: str | None = None
    model_name: str = "minicpm-ocr"
    api_key: str | None = field(default=None, repr=False)
    layout_model_dir: str | None = None
    layout_device: str = "cpu"
    request_timeout_seconds: int = 300

    @property
    def is_configured(self) -> bool:
        """Return whether the live server and layout model paths are set."""
        return self.server_url is not None and self.layout_model_dir is not None

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str] | None = None,
    ) -> "MiniCpmSettings":
        """Create validated settings from the process or supplied environment."""
        values = os.environ if environment is None else environment
        mode = values.get("MINICPM_OCR_MODE", "mock").strip().lower()
        if mode not in {"mock", "live"}:
            raise ValueError("MINICPM_OCR_MODE must be 'mock' or 'live'.")

        server_url = values.get("MINICPM_OCR_SERVER_URL", "").strip() or None
        model_name = values.get("MINICPM_OCR_MODEL_NAME", "minicpm-ocr").strip()
        api_key = values.get("MINICPM_OCR_API_KEY", "").strip() or None
        layout_model_dir = (
            values.get("MINICPM_OCR_LAYOUT_MODEL_DIR", "").strip() or None
        )
        layout_device = values.get("MINICPM_OCR_LAYOUT_DEVICE", "cpu").strip()
        try:
            request_timeout_seconds = int(
                values.get("MINICPM_OCR_REQUEST_TIMEOUT_SECONDS", "300")
            )
        except ValueError as error:
            raise ValueError(
                "MINICPM_OCR_REQUEST_TIMEOUT_SECONDS must be an integer."
            ) from error
        if request_timeout_seconds < 1:
            raise ValueError(
                "MINICPM_OCR_REQUEST_TIMEOUT_SECONDS must be positive."
            )

        return cls(
            mode=mode,
            server_url=server_url,
            model_name=model_name or "minicpm-ocr",
            api_key=api_key,
            layout_model_dir=layout_model_dir,
            layout_device=layout_device or "cpu",
            request_timeout_seconds=request_timeout_seconds,
        )
