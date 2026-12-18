from fastapi import FastAPI

from app.routes import router

app = FastAPI(
    title="FertiScan Mini API",
    description="OCR API for the FertiScan Mini frontend.",
    version="0.1.0",
)

app.include_router(router)
