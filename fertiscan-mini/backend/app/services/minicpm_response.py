"""Maps the SDK page JSON into the API response, including normalized boxes."""

from typing import Literal

from pydantic import BaseModel, Field, FiniteFloat

from app.schemas import EngineId, OcrBox, OcrResponse


class MiniCpmOcrResponseError(ValueError):
    pass


class _SdkMessage(BaseModel):
    content: str


class _SdkChoice(BaseModel):
    message: _SdkMessage


class _SdkBlock(BaseModel):
    order: int = Field(ge=0)
    bbox: tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat] | None = None
    content: str
    status: Literal["ok", "failed", "skipped_no_vlm", "skipped_seal"]


class _SdkOcr(BaseModel):
    coordinate_space: Literal["processed_image"]
    image_width: int = Field(gt=0)
    image_height: int = Field(gt=0)
    blocks: list[_SdkBlock]


class _SdkPageResponse(BaseModel):
    choices: list[_SdkChoice]
    ocr: _SdkOcr


def map_minicpm_page_response(
    response: dict[str, object],
    processing_time_ms: int,
) -> OcrResponse:
    """Validate an SDK page result and map its text and boxes to the API schema."""
    page = _SdkPageResponse.model_validate(response)
    if len(page.choices) != 1:
        raise MiniCpmOcrResponseError(
            "Expected exactly one MiniCPM-OCR response choice."
        )

    boxes = []
    for block in page.ocr.blocks:
        if block.status == "failed":
            raise MiniCpmOcrResponseError(
                f"MiniCPM-OCR failed to recognize block {block.order}."
            )
        if block.status != "ok" or not block.content.strip() or block.bbox is None:
            continue

        x1, y1, x2, y2 = block.bbox
        if not (
            0 <= x1 < x2 <= page.ocr.image_width
            and 0 <= y1 < y2 <= page.ocr.image_height
        ):
            raise MiniCpmOcrResponseError(
                f"MiniCPM-OCR returned invalid coordinates for block {block.order}."
            )

        boxes.append(
            OcrBox(
                id=f"block-{block.order}",
                text=block.content,
                x=100 * x1 / page.ocr.image_width,
                y=100 * y1 / page.ocr.image_height,
                width=100 * (x2 - x1) / page.ocr.image_width,
                height=100 * (y2 - y1) / page.ocr.image_height,
            )
        )

    return OcrResponse(
        engine=EngineId.MINICPM,
        text=page.choices[0].message.content,
        boxes=boxes or None,
        processing_time_ms=processing_time_ms,
        raw_sdk_response=response,
    )
