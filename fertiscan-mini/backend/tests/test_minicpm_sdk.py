import json
from collections.abc import Mapping
from io import BytesIO
from pathlib import Path
from urllib.error import URLError

import pytest

from app.services.minicpm_response import MiniCpmOcrResponseError
from app.services.minicpm_sdk import (
    MiniCpmSdkUnavailableError,
    MiniCpmServerUnavailableError,
    _load_sdk,
    minicpm_unavailable_reason,
    run_minicpm_ocr,
)
from app.settings import MiniCpmSettings

SDK_RESPONSE = {
    "choices": [{"message": {"content": "FERTILIZER\nNPK 10-10-10"}}],
    "ocr": {
        "coordinate_space": "processed_image",
        "image_width": 1000,
        "image_height": 2000,
        "blocks": [
            {
                "order": 0,
                "bbox": [100, 200, 600, 300],
                "content": "FERTILIZER",
                "status": "ok",
            }
        ],
    },
}


class FakeSdk:
    config_path = "fake-sdk-config.yaml"

    def __init__(self) -> None:
        """Initialize captured SDK inputs and a fake run configuration."""
        self.overrides: dict[str, object] = {}
        self.input_path: Path | None = None
        self.run_root: Path | None = None
        self.temp_dir: Path | None = None
        self.config: dict[str, object] = {"_meta": {}}

    def load_config(self, config_path: str, *, overrides: dict[str, object]) -> object:
        """Capture runner configuration and resolve temporary input paths."""
        assert config_path == self.config_path
        self.overrides = overrides
        input_config = overrides["input"]
        run_config = overrides["run"]
        assert isinstance(input_config, Mapping)
        assert isinstance(run_config, Mapping)
        self.input_path = Path(str(input_config["file_path"]))
        self.run_root = Path(str(run_config["run_root"]))
        self.temp_dir = self.input_path.parent
        return self.config

    def pipelined_run(self, config: object) -> object:
        """Write a fixture page response as the SDK pipeline would."""
        assert config is self.config
        assert self.input_path is not None
        assert self.run_root is not None
        assert self.input_path.read_bytes() == b"\xff\xd8\xfffixture"

        result_dir = self.run_root / "fake-run" / "pages_json"
        result_dir.mkdir(parents=True)
        (result_dir / "page-0001.json").write_text(
            json.dumps(SDK_RESPONSE),
            encoding="utf-8",
        )
        metadata = self.config["_meta"]
        assert isinstance(metadata, dict)
        metadata["run_dir"] = str(result_dir.parent)
        return None


def make_settings(layout_model_dir: Path) -> MiniCpmSettings:
    """Create live settings pointing to the fixture OCR server and model."""
    return MiniCpmSettings(
        mode="live",
        server_url="http://ocr.internal:18499",
        model_name="minicpm-ocr",
        api_key="test-key",
        layout_model_dir=str(layout_model_dir),
        layout_device="cpu",
        request_timeout_seconds=42,
    )


def prepare_layout_model(directory: Path) -> None:
    """Create the required placeholder files for a ready layout model."""
    directory.mkdir()
    for filename in ("inference.pdiparams", "inference.json", "inference.yml"):
        (directory / filename).write_text("fixture", encoding="utf-8")


def allow_vllm(monkeypatch) -> None:
    """Simulate a ready vLLM models endpoint for SDK-runner tests."""
    monkeypatch.setattr(
        "app.services.minicpm_sdk.urlopen",
        lambda request, timeout: BytesIO(
            json.dumps({"data": [{"id": "minicpm-ocr"}]}).encode()
        ),
    )


def test_vllm_availability_reports_connection_failure(monkeypatch, tmp_path) -> None:
    """Detect a stopped vLLM endpoint without waiting for the SDK timeout."""
    layout_model_dir = tmp_path / "layout-model"
    prepare_layout_model(layout_model_dir)

    def unavailable(request, timeout):
        raise URLError("connection refused")

    monkeypatch.setattr("app.services.minicpm_sdk.urlopen", unavailable)
    reason = minicpm_unavailable_reason(make_settings(layout_model_dir))

    assert reason is not None
    assert "vLLM is not reachable" in reason
    assert "mock results are shown instead" in reason


def test_vllm_availability_checks_configured_model(monkeypatch, tmp_path) -> None:
    """Do not report live mode when vLLM serves a different model name."""
    layout_model_dir = tmp_path / "layout-model"
    prepare_layout_model(layout_model_dir)
    monkeypatch.setattr(
        "app.services.minicpm_sdk.urlopen",
        lambda request, timeout: BytesIO(
            json.dumps({"data": [{"id": "different-model"}]}).encode()
        ),
    )

    reason = minicpm_unavailable_reason(make_settings(layout_model_dir))

    assert reason is not None
    assert "model 'minicpm-ocr' is not served" in reason


def test_runner_configures_sdk_maps_response_and_cleans_temp_files(
    monkeypatch,
    tmp_path,
) -> None:
    """Verify SDK configuration, result mapping, and temporary-file cleanup."""
    layout_model_dir = tmp_path / "layout-model"
    prepare_layout_model(layout_model_dir)
    allow_vllm(monkeypatch)
    fake_sdk = FakeSdk()
    monkeypatch.setattr("app.services.minicpm_sdk._load_sdk", lambda: fake_sdk)

    result = run_minicpm_ocr(
        b"\xff\xd8\xfffixture",
        "image/jpeg",
        make_settings(layout_model_dir),
    )

    engine = fake_sdk.overrides["engine"]
    layout = fake_sdk.overrides["layout"]
    upright = fake_sdk.overrides["upright"]
    assert isinstance(engine, Mapping)
    assert isinstance(layout, Mapping)
    assert isinstance(upright, Mapping)
    assert engine["server_url"] == "http://ocr.internal:18499"
    assert engine["model_name"] == "minicpm-ocr"
    assert engine["api_key"] == "test-key"
    assert engine["request_timeout_sec"] == 42
    assert engine["request_ready_timeout_sec"] == 5
    assert engine["startup_timeout_sec"] == 5
    assert layout["model_dir"] == str(layout_model_dir)
    assert upright["enabled"] is False
    assert result.engine == "minicpm"
    assert result.text == "FERTILIZER\nNPK 10-10-10"
    assert result.boxes is not None
    assert result.boxes[0].x == pytest.approx(10)
    assert fake_sdk.temp_dir is not None
    assert not fake_sdk.temp_dir.exists()


def test_runner_requires_complete_layout_model_directory(tmp_path) -> None:
    """Verify the runner refuses missing layout-model files."""
    settings = make_settings(tmp_path / "missing-layout-model")

    with pytest.raises(MiniCpmServerUnavailableError, match="missing or incomplete"):
        run_minicpm_ocr(b"\xff\xd8\xfffixture", "image/jpeg", settings)


def test_sdk_loader_reports_missing_sdk_dependencies(monkeypatch) -> None:
    """Verify SDK import failures are translated into an actionable error."""

    def missing_module(name: str) -> object:
        """Simulate a missing SDK or one of its imports."""
        assert name == "minicpmvocr"
        raise ModuleNotFoundError("No module named 'minicpmvocr'")

    monkeypatch.setattr(
        "app.services.minicpm_sdk.importlib.import_module",
        missing_module,
    )

    with pytest.raises(
        MiniCpmSdkUnavailableError, match="SDK or one of its dependencies"
    ) as error:
        _load_sdk()

    assert isinstance(error.value.__cause__, ModuleNotFoundError)


def test_sdk_loader_rejects_an_unexpected_sdk_api(monkeypatch) -> None:
    """Verify incompatible SDK versions fail with a clear error."""
    from types import SimpleNamespace

    monkeypatch.setattr(
        "app.services.minicpm_sdk.importlib.import_module",
        lambda name: SimpleNamespace(
            load_config=None, pipelined_run=lambda config: None
        ),
    )

    with pytest.raises(
        MiniCpmSdkUnavailableError, match="does not expose its expected API"
    ):
        _load_sdk()


def test_runner_cleans_temporary_files_when_sdk_fails(monkeypatch, tmp_path) -> None:
    """Verify temporary upload files are removed even if inference raises."""
    layout_model_dir = tmp_path / "layout-model"
    prepare_layout_model(layout_model_dir)
    allow_vllm(monkeypatch)
    fake_sdk = FakeSdk()

    def fail_during_run(config: object) -> object:
        """Simulate an inference failure after the upload has been staged."""
        assert fake_sdk.input_path is not None
        fake_sdk.temp_dir = fake_sdk.input_path.parent
        raise RuntimeError("vLLM request failed")

    fake_sdk.pipelined_run = fail_during_run
    monkeypatch.setattr("app.services.minicpm_sdk._load_sdk", lambda: fake_sdk)

    with pytest.raises(RuntimeError, match="vLLM request failed"):
        run_minicpm_ocr(
            b"\xff\xd8\xfffixture",
            "image/jpeg",
            make_settings(layout_model_dir),
        )

    assert fake_sdk.temp_dir is not None
    assert not fake_sdk.temp_dir.exists()


def test_runner_rejects_multiple_page_responses(monkeypatch, tmp_path) -> None:
    """Verify the runner requires exactly one page for a single image upload."""
    layout_model_dir = tmp_path / "layout-model"
    prepare_layout_model(layout_model_dir)
    allow_vllm(monkeypatch)
    fake_sdk = FakeSdk()

    def write_multiple_pages(config: object) -> object:
        """Write two page fixtures to simulate an unexpected SDK result."""
        FakeSdk.pipelined_run(fake_sdk, config)
        assert fake_sdk.run_root is not None
        result_dir = fake_sdk.run_root / "fake-run" / "pages_json"
        (result_dir / "page-0002.json").write_text(
            json.dumps(SDK_RESPONSE),
            encoding="utf-8",
        )
        return None

    fake_sdk.pipelined_run = write_multiple_pages
    monkeypatch.setattr("app.services.minicpm_sdk._load_sdk", lambda: fake_sdk)

    with pytest.raises(MiniCpmOcrResponseError, match="Expected one page response"):
        run_minicpm_ocr(
            b"\xff\xd8\xfffixture",
            "image/jpeg",
            make_settings(layout_model_dir),
        )
