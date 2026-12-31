"""Pydantic response models and validation for engines, OCR results,
and bounding boxes."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class EngineId(StrEnum):
    MINICPM = "minicpm"
    PADDLEOCR = "paddleocr"


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class EngineInfo(BaseModel):
    id: EngineId
    name: str
    mode: Literal["mock", "live"] = "mock"
    supports_bounding_boxes: bool
    error_message: str | None = None


class EnginesResponse(BaseModel):
    engines: list[EngineInfo]


class OcrBox(BaseModel):
    id: str
    text: str
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    width: float = Field(gt=0, le=100)
    height: float = Field(gt=0, le=100)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def stays_within_image(self) -> "OcrBox":
        """Reject boxes whose right or bottom edge exceeds the image."""
        if self.x + self.width > 100 or self.y + self.height > 100:
            raise ValueError("Bounding box must stay within the image")
        return self


class OcrResponse(BaseModel):
    engine: EngineId
    text: str
    mode: Literal["mock", "live"] = "live"
    boxes: list[OcrBox] | None = None
    processing_time_ms: int = Field(ge=0)
    raw_sdk_response: dict[str, object] | None = None
    warning: str | None = None
