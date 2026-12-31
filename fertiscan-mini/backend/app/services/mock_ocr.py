"""Supplies fixture OCR text and boxes when using mock mode.
It was implemented before the SDK and MiniCPM-OCR were available.
"""

from app.schemas import EngineId, OcrBox, OcrResponse

MOCK_TEXT = {
    EngineId.MINICPM: (
        "FERTILIZER / ENGRAIS\n\n"
        "GUARANTEED ANALYSIS / ANALYSE GARANTIE\n\n"
        "Total Nitrogen (N) / Azote total: 10%\n"
        "Available Phosphate (P₂O₅): 5%\n"
        "Soluble Potash (K₂O): 5%"
    ),
    EngineId.PADDLEOCR: (
        "FERTILIZER / ENGRAIS\n"
        "GUARANTEED ANALYSIS / ANALYSE GARANTIE\n"
        "Total Nitrogen (N) / Azote total: 10%\n"
        "Available Phosphate (P₂O₅): 5%\n"
        "Soluble Potash (K₂O): 5%"
    ),
}

MOCK_BOXES = [
    OcrBox(
        id="product-name",
        text="FERTILIZER / ENGRAIS",
        x=8,
        y=8,
        width=76,
        height=13,
        confidence=0.98,
    ),
    OcrBox(
        id="analysis",
        text="GUARANTEED ANALYSIS / ANALYSE GARANTIE",
        x=9,
        y=31,
        width=79,
        height=18,
        confidence=0.94,
    ),
    OcrBox(
        id="nutrients",
        text="Total Nitrogen (N) / Azote total: 10%",
        x=10,
        y=54,
        width=72,
        height=15,
        confidence=0.91,
    ),
]


def run_mock_ocr(engine: EngineId) -> OcrResponse:
    """Return a representative fixture response for the selected engine."""
    return OcrResponse(
        engine=engine,
        text=MOCK_TEXT[engine],
        mode="mock",
        boxes=MOCK_BOXES,
        processing_time_ms=684 if engine is EngineId.MINICPM else 512,
    )
