from collections.abc import Mapping

import pytest
from httpx import ASGITransport, AsyncClient, Response

from app.main import app
from app.schemas import EngineId, OcrResponse
from app.services.minicpm_response import (
    MiniCpmOcrResponseError,
    map_minicpm_page_response,
)
from app.services.minicpm_sdk import MiniCpmSdkUnavailableError
from app.settings import MiniCpmSettings

JPEG_HEADER = b"\xff\xd8\xff"


async def send_request(
    method: str,
    path: str,
    *,
    data: Mapping[str, str] | None = None,
    files: Mapping[str, tuple[str, bytes, str]] | None = None,
) -> Response:
    """Send an in-process request to the FastAPI application."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        return await client.request(method, path, data=data, files=files)


@pytest.mark.anyio
async def test_health_reports_running() -> None:
    """Verify the health endpoint reports a successful response."""
    response = await send_request("GET", "/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.anyio
async def test_engines_are_mocked_by_default() -> None:
    """Verify the default engine list reports mock mode."""
    response = await send_request("GET", "/engines")

    assert response.status_code == 200
    payload = response.json()
    assert [engine["id"] for engine in payload["engines"]] == [
        "minicpm",
        "doctr",
    ]
    assert all(engine["mode"] == "mock" for engine in payload["engines"])


@pytest.mark.anyio
async def test_engines_report_live_mode_when_configured(monkeypatch, tmp_path) -> None:
    """Verify MiniCPM is listed as live when its required settings are present."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.setenv("MINICPM_OCR_SERVER_URL", "http://ocr.internal:18499")
    monkeypatch.setenv("MINICPM_OCR_LAYOUT_MODEL_DIR", str(tmp_path))

    response = await send_request("GET", "/engines")

    assert response.status_code == 200
    engines = response.json()["engines"]
    assert engines[0]["id"] == "minicpm"
    assert engines[0]["mode"] == "live"
    assert engines[1]["mode"] == "mock"


@pytest.mark.anyio
async def test_engines_report_invalid_live_configuration(monkeypatch) -> None:
    """Verify invalid MiniCPM settings produce a service-unavailable response."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.setenv("MINICPM_OCR_REQUEST_TIMEOUT_SECONDS", "invalid")

    response = await send_request("GET", "/engines")

    assert response.status_code == 503
    assert "MINICPM_OCR_REQUEST_TIMEOUT_SECONDS" in response.json()["detail"]


@pytest.mark.anyio
async def test_ocr_returns_mock_text_and_boxes() -> None:
    """Verify a valid image request returns the mock OCR result."""
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "minicpm"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["engine"] == "minicpm"
    assert payload["text"].startswith("FERTILIZER")
    assert payload["boxes"][0]["text"] == "FERTILIZER / ENGRAIS"


@pytest.mark.anyio
async def test_live_ocr_requires_server_and_layout_configuration(monkeypatch) -> None:
    """Verify live OCR rejects requests without server and layout settings."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.delenv("MINICPM_OCR_SERVER_URL", raising=False)
    monkeypatch.delenv("MINICPM_OCR_LAYOUT_MODEL_DIR", raising=False)

    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "minicpm"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 503
    assert "MINICPM_OCR_SERVER_URL" in response.json()["detail"]


@pytest.mark.anyio
async def test_live_ocr_reports_missing_sdk_support(monkeypatch, tmp_path) -> None:
    """Verify SDK unavailability is returned as a service-unavailable error."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.setenv("MINICPM_OCR_SERVER_URL", "http://ocr.internal:18499")
    monkeypatch.setenv("MINICPM_OCR_LAYOUT_MODEL_DIR", str(tmp_path))

    def sdk_unavailable(
        content: bytes,
        content_type: str,
        settings: MiniCpmSettings,
    ) -> OcrResponse:
        """Simulate a missing SDK dependency in the live runner."""
        raise MiniCpmSdkUnavailableError("MiniCPM OCR SDK is unavailable.")

    monkeypatch.setattr("app.routes.run_minicpm_ocr", sdk_unavailable)
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "minicpm"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "MiniCPM OCR SDK is unavailable."


@pytest.mark.anyio
async def test_live_ocr_calls_sdk_runner(monkeypatch, tmp_path) -> None:
    """Verify live image uploads are passed to the SDK runner."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.setenv("MINICPM_OCR_SERVER_URL", "http://ocr.internal:18499")
    monkeypatch.setenv("MINICPM_OCR_LAYOUT_MODEL_DIR", str(tmp_path))
    runner_calls: list[tuple[bytes, str, str | None]] = []

    def fake_run(
        content: bytes,
        content_type: str,
        settings: MiniCpmSettings,
    ) -> OcrResponse:
        """Capture the runner inputs and return a representative OCR result."""
        runner_calls.append((content, content_type, settings.server_url))
        return OcrResponse(
            engine=EngineId.MINICPM,
            text="Live OCR text",
            processing_time_ms=12,
            raw_sdk_response={"choices": [{"message": {"content": "Live OCR text"}}]},
        )

    monkeypatch.setattr("app.routes.run_minicpm_ocr", fake_run)

    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "minicpm"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 200
    assert response.json()["text"] == "Live OCR text"
    assert response.json()["raw_sdk_response"] == {
        "choices": [{"message": {"content": "Live OCR text"}}]
    }
    assert runner_calls == [
        (JPEG_HEADER + b"fixture", "image/jpeg", "http://ocr.internal:18499")
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("filename", "content_type", "content"),
    [
        ("label.jpg", "image/jpeg", JPEG_HEADER + b"fixture"),
        ("label.png", "image/png", b"\x89PNG\r\n\x1a\nfixture"),
        ("label.webp", "image/webp", b"RIFF\x00\x00\x00\x00WEBPfixture"),
    ],
)
async def test_ocr_accepts_supported_image_formats(
    filename: str,
    content_type: str,
    content: bytes,
) -> None:
    """Verify all advertised image types pass signature validation."""
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": (filename, content, content_type)},
    )

    assert response.status_code == 200
    assert response.json()["engine"] == "doctr"


@pytest.mark.anyio
async def test_ocr_rejects_empty_image() -> None:
    """Verify empty uploads receive a client error."""
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": ("empty.jpg", b"", "image/jpeg")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "The uploaded image is empty."


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("filename", "content_type", "content"),
    [
        ("label.gif", "image/gif", b"GIF89a"),
        ("label.png", "image/png", b"not a PNG"),
        ("label.webp", "image/webp", b"not a WebP"),
    ],
)
async def test_ocr_rejects_unsupported_or_mismatched_image_types(
    filename: str,
    content_type: str,
    content: bytes,
) -> None:
    """Verify unsupported media types and invalid file signatures are rejected."""
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": (filename, content, content_type)},
    )

    assert response.status_code == 415


@pytest.mark.anyio
async def test_ocr_accepts_an_image_at_the_size_limit() -> None:
    """Verify an upload exactly at the 10 MB limit is accepted."""
    content = JPEG_HEADER + b"x" * (10 * 1024 * 1024 - len(JPEG_HEADER))
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": ("label.jpg", content, "image/jpeg")},
    )

    assert response.status_code == 200


@pytest.mark.anyio
async def test_doctr_mock_is_independent_of_invalid_minicpm_configuration(
    monkeypatch,
) -> None:
    """Verify docTR mock requests do not require MiniCPM configuration."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "invalid")
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 200
    assert response.json()["engine"] == "doctr"


@pytest.mark.anyio
async def test_live_ocr_reports_invalid_sdk_results_as_bad_gateway(
    monkeypatch,
    tmp_path,
) -> None:
    """Verify invalid SDK page results are surfaced as upstream errors."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.setenv("MINICPM_OCR_SERVER_URL", "http://ocr.internal:18499")
    monkeypatch.setenv("MINICPM_OCR_LAYOUT_MODEL_DIR", str(tmp_path))

    def invalid_result(
        content: bytes,
        content_type: str,
        settings: MiniCpmSettings,
    ) -> OcrResponse:
        """Simulate a malformed SDK response from the live runner."""
        raise MiniCpmOcrResponseError("The SDK page result is invalid.")

    monkeypatch.setattr("app.routes.run_minicpm_ocr", invalid_result)
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "minicpm"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "The SDK page result is invalid."


@pytest.mark.anyio
async def test_live_ocr_reports_invalid_sdk_schema_as_bad_gateway(
    monkeypatch,
    tmp_path,
) -> None:
    """Verify SDK schema validation errors become upstream HTTP errors."""
    monkeypatch.setenv("MINICPM_OCR_MODE", "live")
    monkeypatch.setenv("MINICPM_OCR_SERVER_URL", "http://ocr.internal:18499")
    monkeypatch.setenv("MINICPM_OCR_LAYOUT_MODEL_DIR", str(tmp_path))

    def malformed_result(
        content: bytes,
        content_type: str,
        settings: MiniCpmSettings,
    ) -> OcrResponse:
        """Simulate an SDK response missing required page fields."""
        return map_minicpm_page_response({}, processing_time_ms=12)

    monkeypatch.setattr("app.routes.run_minicpm_ocr", malformed_result)
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "minicpm"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 502
    assert "choices" in response.json()["detail"]


@pytest.mark.anyio
async def test_ocr_rejects_mismatched_image_content() -> None:
    """Verify image bytes that disagree with the declared type are rejected."""
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": ("label.png", b"not a PNG", "image/png")},
    )

    assert response.status_code == 415


@pytest.mark.anyio
async def test_ocr_rejects_unknown_engine() -> None:
    """Verify requests for unsupported engine IDs fail validation."""
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "unknown"},
        files={"image": ("label.jpg", JPEG_HEADER + b"fixture", "image/jpeg")},
    )

    assert response.status_code == 422


@pytest.mark.anyio
async def test_ocr_rejects_oversized_images() -> None:
    """Verify uploads larger than the configured size limit are rejected."""
    content = JPEG_HEADER + b"x" * (10 * 1024 * 1024)
    response = await send_request(
        "POST",
        "/ocr",
        data={"engine": "doctr"},
        files={"image": ("label.jpg", content, "image/jpeg")},
    )

    assert response.status_code == 413
