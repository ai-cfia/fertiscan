import pytest
from enum import Enum
from pathlib import Path

from app.schemas import EngineId
from app.services.paddleocr_response import (
    PaddleOcrResponseError,
    map_paddleocr_result,
)


def test_maps_paddleocr_text_scores_and_pixel_boxes() -> None:
    response = map_paddleocr_result(
        {
            "res": {
                "rec_texts": [" Product ", "10-10-10"],
                "rec_scores": [0.98, 0.9],
                "rec_boxes": [[10, 20, 110, 60], [20, 80, 120, 110]],
            }
        },
        image_width=200,
        image_height=200,
        processing_time_ms=123,
    )

    assert response.engine is EngineId.PADDLEOCR
    assert response.text == "Product\n10-10-10"
    assert response.processing_time_ms == 123
    assert response.boxes is not None
    assert response.boxes[0].model_dump() == {
        "id": "line-1",
        "text": "Product",
        "x": 5,
        "y": 10,
        "width": 50,
        "height": 20,
        "confidence": 0.98,
    }


def test_maps_polygon_boxes_and_empty_recognition() -> None:
    response = map_paddleocr_result(
        {
            "rec_texts": ["", "Text"],
            "rec_scores": [0.99, 0.8],
            "dt_polys": [
                [[0, 0], [10, 0], [10, 5], [0, 5]],
                [[20, 30], [60, 30], [60, 50], [20, 50]],
            ],
        },
        image_width=100,
        image_height=100,
        processing_time_ms=5,
    )

    assert response.text == "Text"
    assert response.boxes is not None
    assert len(response.boxes) == 1
    assert response.boxes[0].id == "line-2"
    assert response.boxes[0].x == 20
    assert response.boxes[0].confidence == 0.8


def test_includes_paddleocr_result_json_in_response() -> None:
    raw = {
        "res": {
            "rec_texts": ["Fertilizer"],
            "rec_scores": [0.95],
            "rec_boxes": [[2, 1, 18, 8]],
        }
    }

    response = map_paddleocr_result(
        raw,
        image_width=20,
        image_height=10,
        processing_time_ms=25,
    )

    assert response.raw_sdk_response == raw


def test_paddleocr_result_json_excludes_large_unrelated_fields() -> None:
    response = map_paddleocr_result(
        {
            "res": {
                "rec_texts": ["Fertilizer"],
                "rec_scores": [0.95],
                "rec_boxes": [[2, 1, 18, 8]],
                "input_img": "large-binary-value",
                "model_settings": {"some": "large metadata"},
            }
        },
        image_width=20,
        image_height=10,
        processing_time_ms=25,
    )

    assert response.raw_sdk_response == {
        "res": {
            "rec_texts": ["Fertilizer"],
            "rec_scores": [0.95],
            "rec_boxes": [[2, 1, 18, 8]],
        }
    }


def test_converts_paddleocr_nonstandard_values_to_json() -> None:
    class ResultKind(Enum):
        GENERAL = "general"

    class ArrayLike:
        def tolist(self) -> list[object]:
            return [[2.0, 1.0, 18.0, 8.0]]

    class ScalarLike:
        def item(self) -> float:
            return 0.75

    response = map_paddleocr_result(
        {
            "res": {
                "rec_texts": ["Fertilizer"],
                "rec_scores": [0.75],
                "rec_boxes": ArrayLike(),
                "text_type": ResultKind.GENERAL,
                "input_path": Path("/tmp/label.png"),
                "extra": {b"raw", "value"},
                "scalar": ScalarLike(),
            }
        },
        image_width=20,
        image_height=10,
        processing_time_ms=25,
    )

    assert response.raw_sdk_response is not None
    assert response.raw_sdk_response["res"]["rec_texts"] == ["Fertilizer"]


def test_accepts_paddleocr_json_property_and_falls_back_for_unknown_result() -> None:
    class ResultWithJsonProperty:
        json = {
            "res": {
                "rec_texts": ["Property"],
                "rec_scores": [0.8],
                "rec_boxes": [[1, 2, 11, 12]],
            }
        }

    property_response = map_paddleocr_result(
        ResultWithJsonProperty(),
        image_width=20,
        image_height=20,
        processing_time_ms=10,
    )
    assert property_response.text == "Property"
    assert property_response.raw_sdk_response == ResultWithJsonProperty.json


@pytest.mark.parametrize(
    "result",
    [
        {"rec_texts": ["Text"], "rec_boxes": []},
        {"rec_texts": ["Text"], "rec_scores": [1.2], "rec_boxes": [[0, 0, 10, 10]]},
        {"rec_texts": ["Text"], "rec_boxes": [[-1, 0, 10, 10]]},
    ],
)
def test_rejects_malformed_or_out_of_bounds_results(result) -> None:
    with pytest.raises(PaddleOcrResponseError):
        map_paddleocr_result(
            result,
            image_width=100,
            image_height=100,
            processing_time_ms=5,
        )
