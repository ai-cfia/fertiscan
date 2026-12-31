import pytest
from pydantic import ValidationError

from app.services.minicpm_response import (
    MiniCpmOcrResponseError,
    map_minicpm_page_response,
)


def make_sdk_response(
    *,
    blocks: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Build a representative SDK page response with optional OCR blocks."""
    return {
        "choices": [{"message": {"content": "FERTILIZER\nNPK 10-10-10"}}],
        "ocr": {
            "coordinate_space": "processed_image",
            "image_width": 1000,
            "image_height": 2000,
            "blocks": blocks
            if blocks is not None
            else [
                {
                    "order": 0,
                    "bbox": [100, 200, 600, 300],
                    "content": "FERTILIZER",
                    "status": "ok",
                    "score": 0.97,
                }
            ],
        },
    }


def test_maps_sdk_text_and_pixel_box_to_api_response() -> None:
    """Verify SDK text and pixel coordinates map to normalized API fields."""
    result = map_minicpm_page_response(make_sdk_response(), processing_time_ms=321)

    assert result.engine == "minicpm"
    assert result.text == "FERTILIZER\nNPK 10-10-10"
    assert result.processing_time_ms == 321
    assert result.raw_sdk_response == make_sdk_response()
    assert result.boxes is not None
    assert result.boxes[0].id == "block-0"
    assert result.boxes[0].text == "FERTILIZER"
    assert result.boxes[0].x == pytest.approx(10)
    assert result.boxes[0].y == pytest.approx(10)
    assert result.boxes[0].width == pytest.approx(50)
    assert result.boxes[0].height == pytest.approx(5)
    assert result.boxes[0].confidence is None


def test_skips_intentionally_skipped_blocks() -> None:
    """Verify skipped SDK blocks are omitted from the returned boxes."""
    response = make_sdk_response(
        blocks=[
            {
                "order": 0,
                "content": "Logo",
                "status": "skipped_no_vlm",
            }
        ]
    )

    result = map_minicpm_page_response(response, processing_time_ms=100)

    assert result.text == "FERTILIZER\nNPK 10-10-10"
    assert result.boxes is None


def test_skips_successful_blocks_without_text_or_coordinates() -> None:
    """Verify incomplete successful blocks do not become unusable UI boxes."""
    response = make_sdk_response(
        blocks=[
            {
                "order": 0,
                "bbox": [100, 200, 600, 300],
                "content": "   ",
                "status": "ok",
            },
            {
                "order": 1,
                "content": "No coordinates",
                "status": "ok",
            },
        ]
    )

    result = map_minicpm_page_response(response, processing_time_ms=100)

    assert result.boxes is None


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"choices": [], "ocr": {}},
        {
            "choices": [{"message": {"content": "text"}}],
            "ocr": {
                "coordinate_space": "original_image",
                "image_width": 100,
                "image_height": 100,
                "blocks": [],
            },
        },
        {
            "choices": [{"message": {"content": "text"}}],
            "ocr": {
                "coordinate_space": "processed_image",
                "image_width": 100,
                "image_height": 100,
                "blocks": [
                    {
                        "order": 0,
                        "content": "text",
                        "status": "unknown",
                    }
                ],
            },
        },
    ],
)
def test_rejects_malformed_sdk_page_responses(
    response: dict[str, object],
) -> None:
    """Verify missing or unsupported SDK page fields fail validation."""
    with pytest.raises(ValidationError):
        map_minicpm_page_response(response, processing_time_ms=100)


def test_rejects_failed_blocks_instead_of_returning_partial_success() -> None:
    """Verify a failed SDK block raises an explicit response error."""
    response = make_sdk_response(
        blocks=[
            {
                "order": 3,
                "bbox": [100, 200, 600, 300],
                "content": "",
                "status": "failed",
            }
        ]
    )

    with pytest.raises(MiniCpmOcrResponseError, match="block 3"):
        map_minicpm_page_response(response, processing_time_ms=100)


def test_rejects_boxes_outside_processed_image() -> None:
    """Verify bounding boxes outside the processed image are rejected."""
    response = make_sdk_response(
        blocks=[
            {
                "order": 0,
                "bbox": [900, 200, 1100, 300],
                "content": "FERTILIZER",
                "status": "ok",
            }
        ]
    )

    with pytest.raises(MiniCpmOcrResponseError, match="invalid coordinates"):
        map_minicpm_page_response(response, processing_time_ms=100)
