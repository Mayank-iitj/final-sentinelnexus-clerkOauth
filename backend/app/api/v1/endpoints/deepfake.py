from fastapi import APIRouter, Depends, UploadFile, File, HTTPException
from loguru import logger
from app.api.v1.deps import get_current_active_user
from app.core.rate_limit import safe_rate_limiter
from app.services.scanners.deepfake_scanner import DeepfakeScanner

router = APIRouter(prefix="/analysis/df", tags=["deepfake"])

_IMAGE_MAGIC_PREFIXES = (
    b"\x89PNG\r\n\x1a\n",  # PNG
    b"\xff\xd8\xff",       # JPEG
    b"GIF87a",             # GIF
    b"GIF89a",             # GIF
    b"RIFF",               # WEBP (RIFF....WEBP)
)


@router.post("/scan", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
async def scan_deepfake(
    file: UploadFile = File(...),
    user=Depends(get_current_active_user)
):
    content_type = (file.content_type or "").lower()
    if not content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are supported")

    try:
        content = await file.read()
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File too large (max 10MB)")
        if not any(content.startswith(sig) for sig in _IMAGE_MAGIC_PREFIXES):
            raise HTTPException(status_code=400, detail="Invalid or unsupported image file signature")

        verdict, confidence, meta = DeepfakeScanner.analyze_image(content)

        return {
            "verdict": verdict,
            "confidence_score": confidence,
            "meta": meta
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Deepfake API Error: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to process image for deepfake detection")
