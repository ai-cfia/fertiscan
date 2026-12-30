from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from app.schemas import (
    EngineId,
    EngineInfo,
    EnginesResponse,
    HealthResponse,
    OcrResponse,
)
from app.services.minicpm_response import MiniCpmOcrResponseError
from app.services.minicpm_sdk import (
    MiniCpmSdkUnavailableError,
    MiniCpmServerUnavailableError,
    minicpm_unavailable_reason,
    run_minicpm_ocr,
)
from app.services.mock_ocr import run_mock_ocr
from app.services.paddleocr import PaddleOcrUnavailableError, run_paddle_ocr
from app.settings import MiniCpmSettings, PaddleOcrSettings

router = APIRouter()

MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024
IMAGE_SIGNATURES = {
    "image/jpeg": lambda content: content.startswith(b"\xff\xd8\xff"),
    "image/png": lambda content: content.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/webp": lambda content: (
        len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"
    ),
}


def _minicpm_settings() -> MiniCpmSettings:
    """Load MiniCPM settings and expose invalid configuration as HTTP 503."""
    try:
        return MiniCpmSettings.from_environment()
    except ValueError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Invalid MiniCPM configuration: {error}",
        ) from error


def _paddleocr_settings() -> PaddleOcrSettings:
    """Load PaddleOCR settings and expose invalid configuration as HTTP 503."""
    try:
        return PaddleOcrSettings.from_environment()
    except ValueError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Invalid PaddleOCR configuration: {error}",
        ) from error


@router.get("/health", response_model=HealthResponse, tags=["health"])
def health() -> HealthResponse:
    """Report that the API process is responsive."""
    return HealthResponse()


@router.get("/engines", response_model=EnginesResponse, tags=["engines"])
def engines() -> EnginesResponse:
    """List supported OCR engines and their current modes."""
    minicpm_settings = _minicpm_settings()
    paddleocr_settings = _paddleocr_settings()
    minicpm_error = minicpm_unavailable_reason(minicpm_settings)
    return EnginesResponse(
        engines=[
            EngineInfo(
                id=EngineId.MINICPM,
                name="MiniCPM-OCR",
                mode=(
                    "mock"
                    if minicpm_error is not None
                    else minicpm_settings.mode
                ),
                supports_bounding_boxes=True,
                error_message=minicpm_error,
            ),
            EngineInfo(
                id=EngineId.PADDLEOCR,
                name="PaddleOCR",
                mode=paddleocr_settings.mode,
                supports_bounding_boxes=True,
            ),
        ]
    )


@router.post("/ocr", response_model=OcrResponse, tags=["ocr"])
async def ocr(
    image: Annotated[UploadFile, File()],
    engine: Annotated[EngineId, Form()],
) -> OcrResponse:
    """Validate an uploaded image and return OCR results from the selected engine."""
    try:
        if image.content_type not in IMAGE_SIGNATURES:
            raise HTTPException(
                status_code=415,
                detail="Upload a JPEG, PNG, or WebP image.",
            )

        content = await image.read(MAX_IMAGE_SIZE_BYTES + 1)
        if not content:
            raise HTTPException(status_code=400, detail="The uploaded image is empty.")
        if len(content) > MAX_IMAGE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="The image must be no larger than 10 MB.",
            )
        if not IMAGE_SIGNATURES[image.content_type](content):
            raise HTTPException(
                status_code=415,
                detail="The image content does not match its declared file type.",
            )

        if engine is EngineId.MINICPM:
            minicpm_settings = _minicpm_settings()
        else:
            minicpm_settings = None

        paddleocr_settings = (
            _paddleocr_settings() if engine is EngineId.PADDLEOCR else None
        )

        if minicpm_settings is not None and minicpm_settings.mode == "live":
            try:
                return await run_in_threadpool(
                    run_minicpm_ocr,
                    content,
                    image.content_type,
                    minicpm_settings,
                )
            except MiniCpmServerUnavailableError as error:
                return run_mock_ocr(engine).model_copy(
                    update={"warning": str(error), "mode": "mock"}
                )
            except MiniCpmSdkUnavailableError as error:
                return run_mock_ocr(engine).model_copy(
                    update={"warning": str(error), "mode": "mock"}
                )
            except (MiniCpmOcrResponseError, ValidationError) as error:
                raise HTTPException(status_code=502, detail=str(error)) from error

        if paddleocr_settings is not None and paddleocr_settings.mode == "live":
            try:
                return await run_in_threadpool(
                    run_paddle_ocr,
                    content,
                    image.content_type,
                    paddleocr_settings,
                )
            except PaddleOcrUnavailableError as error:
                raise HTTPException(status_code=503, detail=str(error)) from error
            except (ValidationError, ValueError) as error:
                raise HTTPException(status_code=502, detail=str(error)) from error

        return run_mock_ocr(engine)
    finally:
        await image.close()
