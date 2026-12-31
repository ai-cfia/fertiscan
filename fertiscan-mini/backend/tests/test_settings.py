import pytest

from app.settings import MiniCpmSettings, PaddleOcrSettings


def test_paddleocr_settings_default_to_mock_cpu() -> None:
    settings = PaddleOcrSettings.from_environment({})

    assert settings.mode == "mock"
    assert settings.device == "cpu"


def test_paddleocr_settings_accept_live_gpu() -> None:
    settings = PaddleOcrSettings.from_environment(
        {"PADDLE_OCR_MODE": "live", "PADDLE_OCR_DEVICE": "GPU:0"}
    )

    assert settings.mode == "live"
    assert settings.device == "gpu:0"


def test_paddleocr_settings_reject_invalid_mode_and_device() -> None:
    with pytest.raises(ValueError, match="PADDLE_OCR_MODE"):
        PaddleOcrSettings.from_environment({"PADDLE_OCR_MODE": "invalid"})

    with pytest.raises(ValueError, match="PADDLE_OCR_DEVICE"):
        PaddleOcrSettings.from_environment({"PADDLE_OCR_DEVICE": "cuda:0"})


def test_minicpm_settings_are_unconfigured_without_server_url() -> None:
    """Verify omitted environment settings leave MiniCPM in mock mode."""
    settings = MiniCpmSettings.from_environment({})

    assert settings.mode == "mock"
    assert settings.server_url is None
    assert settings.model_name == "minicpm-ocr"
    assert settings.api_key is None
    assert not settings.is_configured


def test_minicpm_settings_read_backend_environment_without_repr_secret(
    tmp_path,
) -> None:
    """Verify settings are trimmed and API keys are hidden from repr output."""
    settings = MiniCpmSettings.from_environment(
        {
            "MINICPM_OCR_MODE": "live",
            "MINICPM_OCR_SERVER_URL": " http://ocr.internal:18499 ",
            "MINICPM_OCR_MODEL_NAME": " minicpm-ocr ",
            "MINICPM_OCR_API_KEY": "test-key",
            "MINICPM_OCR_LAYOUT_MODEL_DIR": str(tmp_path),
        }
    )

    assert settings.mode == "live"
    assert settings.server_url == "http://ocr.internal:18499"
    assert settings.model_name == "minicpm-ocr"
    assert settings.api_key == "test-key"
    assert settings.layout_model_dir == str(tmp_path)
    assert settings.is_configured
    assert "test-key" not in repr(settings)


def test_minicpm_settings_reject_invalid_mode_and_timeout() -> None:
    """Verify invalid modes and non-positive timeouts raise clear errors."""
    with pytest.raises(ValueError, match="MINICPM_OCR_MODE"):
        MiniCpmSettings.from_environment({"MINICPM_OCR_MODE": "unknown"})

    with pytest.raises(ValueError, match="must be positive"):
        MiniCpmSettings.from_environment({"MINICPM_OCR_REQUEST_TIMEOUT_SECONDS": "0"})
