"""Maps PaddleOCR prediction output to the API response schema."""

import math
from collections.abc import Mapping
from enum import Enum
from pathlib import PurePath
from typing import Any

from app.schemas import EngineId, OcrBox, OcrResponse


class PaddleOcrResponseError(ValueError):
    pass


def _as_list(value: object, field: str) -> list[object]:
    """Convert Paddle's array-like values into ordinary Python lists."""
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        value = tolist()
    if not isinstance(value, (list, tuple)):
        raise PaddleOcrResponseError(f"PaddleOCR returned invalid {field}.")
    return list(value)


def _coordinate(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PaddleOcrResponseError(f"PaddleOCR returned invalid {field}.")
    coordinate = float(value)
    if not math.isfinite(coordinate):
        raise PaddleOcrResponseError(f"PaddleOCR returned invalid {field}.")
    return coordinate


def _box_coordinates(value: object, field: str) -> tuple[float, float, float, float]:
    coordinates = _as_list(value, field)
    if len(coordinates) == 4 and all(
        isinstance(point, (int, float)) and not isinstance(point, bool)
        for point in coordinates
    ):
        x1, y1, x2, y2 = (_coordinate(point, field) for point in coordinates)
    else:
        points = [_as_list(point, field) for point in coordinates]
        if len(points) < 4 or any(len(point) != 2 for point in points):
            raise PaddleOcrResponseError(f"PaddleOCR returned invalid {field}.")
        xs = [_coordinate(point[0], field) for point in points]
        ys = [_coordinate(point[1], field) for point in points]
        x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
    if x1 >= x2 or y1 >= y2:
        raise PaddleOcrResponseError(f"PaddleOCR returned invalid {field}.")
    return x1, y1, x2, y2


def _json_value(value: Any) -> object:
    """Convert Paddle/PaddleX array-like values into JSON-compatible values."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_json_value(item) for item in sorted(value, key=str)]
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return value.hex()
    if isinstance(value, Enum):
        return _json_value(value.value)
    if isinstance(value, PurePath):
        return str(value)

    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        try:
            return _json_value(tolist())
        except (TypeError, ValueError, OverflowError):
            pass

    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _json_value(item())
        except (TypeError, ValueError):
            pass

    try:
        return str(value)
    except Exception:
        return f"<unserializable {type(value).__name__}>"


def _raw_result_mapping(result: object) -> dict[str, object]:
    """Extract a JSON-compatible payload from PaddleX or plain-dict output."""
    raw = result
    if not isinstance(raw, Mapping):
        json_result = getattr(raw, "json", None)
        if callable(json_result):
            try:
                raw = json_result()
            except (AttributeError, TypeError, ValueError, RuntimeError):
                raw = None
        elif isinstance(json_result, Mapping):
            raw = json_result

    if not isinstance(raw, Mapping):
        raw = getattr(result, "__dict__", None)
    if not isinstance(raw, Mapping):
        return {
            "result_type": type(result).__name__,
            "result": str(result),
        }

    try:
        payload = raw.get("res", raw)
        if not isinstance(payload, Mapping):
            payload = {}

        compact_keys = (
            "rec_texts",
            "rec_scores",
            "rec_boxes",
            "rec_polys",
            "dt_polys",
            "dt_scores",
        )
        compact_payload = {
            key: _json_value(payload[key])
            for key in compact_keys
            if key in payload
        }
        if "res" in raw:
            return {"res": compact_payload}
        return compact_payload
    except PaddleOcrResponseError:
        raise
    except (TypeError, ValueError) as error:
        raise PaddleOcrResponseError(
            "PaddleOCR returned a value that cannot be converted to JSON."
        ) from error


def _result_mapping(raw: Mapping[str, object]) -> Mapping[str, object]:
    """Unwrap PaddleX's `res` envelope or accept a direct result payload."""
    payload = raw.get("res", raw)
    if not isinstance(payload, Mapping):
        raise PaddleOcrResponseError("PaddleOCR returned an invalid result.")
    return payload


def map_paddleocr_result(
    result: object,
    *,
    image_width: int,
    image_height: int,
    processing_time_ms: int,
) -> OcrResponse:
    """Map text, confidence scores, and boxes from one PaddleOCR result."""
    if image_width < 1 or image_height < 1:
        raise PaddleOcrResponseError("The uploaded image has invalid dimensions.")

    raw_payload = _raw_result_mapping(result)
    payload = _result_mapping(raw_payload)
    texts = _as_list(payload.get("rec_texts"), "recognized text")
    box_values = payload.get("rec_boxes")
    box_field = "rec_boxes"
    if box_values is None:
        box_values = payload.get("rec_polys", payload.get("dt_polys"))
        box_field = "text polygons"
    boxes = _as_list(box_values, box_field) if box_values is not None else []

    score_values = payload.get("rec_scores")
    scores = (
        _as_list(score_values, "recognition scores")
        if score_values is not None
        else []
    )
    if len(texts) != len(boxes) or scores and len(scores) != len(texts):
        raise PaddleOcrResponseError(
            "PaddleOCR returned mismatched text, score, and box results."
        )

    recognized_text: list[str] = []
    mapped_boxes: list[OcrBox] = []
    for index, text_value in enumerate(texts):
        if not isinstance(text_value, str):
            raise PaddleOcrResponseError("PaddleOCR returned invalid recognized text.")
        text = text_value.strip()
        if not text:
            continue

        x1, y1, x2, y2 = _box_coordinates(boxes[index], box_field)
        if not (0 <= x1 < x2 <= image_width and 0 <= y1 < y2 <= image_height):
            raise PaddleOcrResponseError(
                f"PaddleOCR returned out-of-bounds coordinates for text {index}."
            )

        confidence = (
            _coordinate(scores[index], "recognition score") if scores else None
        )
        if confidence is not None and not 0 <= confidence <= 1:
            raise PaddleOcrResponseError(
                f"PaddleOCR returned an invalid score for text {index}."
            )
        recognized_text.append(text)
        mapped_boxes.append(
            OcrBox(
                id=f"line-{index + 1}",
                text=text,
                x=100 * x1 / image_width,
                y=100 * y1 / image_height,
                width=100 * (x2 - x1) / image_width,
                height=100 * (y2 - y1) / image_height,
                confidence=confidence,
            )
        )

    return OcrResponse(
        engine=EngineId.PADDLEOCR,
        text="\n".join(recognized_text),
        boxes=mapped_boxes or None,
        processing_time_ms=processing_time_ms,
        raw_sdk_response=raw_payload,
    )
