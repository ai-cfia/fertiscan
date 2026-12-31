import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

from app.services import paddleocr
from app.settings import PaddleOcrSettings


def test_runs_paddleocr_and_maps_single_image_result(monkeypatch, tmp_path) -> None:
    model_arguments: list[dict[str, object]] = []
    model_inputs: list[str] = []

    class FakeImage:
        size = (20, 10)

        def __enter__(self) -> "FakeImage":
            return self

        def __exit__(self, *args: object) -> None:
            return None

    class FakeImageModule:
        @staticmethod
        def open(path: Path) -> FakeImage:
            assert path.is_file()
            return FakeImage()

    class FakePaddleOCR:
        def __init__(self, **kwargs: object) -> None:
            model_arguments.append(kwargs)

        def predict(self, input: str) -> list[object]:
            model_inputs.append(input)
            assert Path(input).is_file()
            return [
                SimpleNamespace(
                    json={
                        "res": {
                            "rec_texts": ["Fertilizer"],
                            "rec_scores": [0.95],
                            "rec_boxes": [[2, 1, 18, 8]],
                        }
                    }
                )
            ]

    monkeypatch.setattr(paddleocr, "_MODELS", {})
    pil_module = ModuleType("PIL")
    pil_module.Image = FakeImageModule
    monkeypatch.setitem(sys.modules, "PIL", pil_module)
    monkeypatch.setattr(
        paddleocr.importlib,
        "import_module",
        lambda name: SimpleNamespace(PaddleOCR=FakePaddleOCR),
    )

    response = paddleocr.run_paddle_ocr(
        b"\x89PNG\r\n\x1a\nfixture",
        "image/png",
        PaddleOcrSettings(mode="live", device="gpu:0"),
    )

    assert response.text == "Fertilizer"
    assert response.boxes is not None
    assert response.boxes[0].x == 10
    assert response.raw_sdk_response == {
        "res": {
            "rec_texts": ["Fertilizer"],
            "rec_scores": [0.95],
            "rec_boxes": [[2, 1, 18, 8]],
        }
    }
    assert model_arguments == [
        {
            "engine": "paddle",
            "device": "gpu:0",
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
        }
    ]
    assert len(model_inputs) == 1
