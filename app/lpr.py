import os
import logging
import tempfile
from typing import List, Dict, Any
from PIL import Image
from fast_alpr import ALPR

logger = logging.getLogger(__name__)

# Cache ALPR instance - initialization is expensive
_cached_alpr = None

def _get_alpr():
    """Get or create cached ALPR instance."""
    global _cached_alpr
    if _cached_alpr is None:
        logger.info("Initializing ALPR (one-time setup)...")
        _cached_alpr = ALPR(
            detector_model="yolo-v9-t-256-license-plate-end2end",
            ocr_model="cct-xs-v1-global-model",
        )
        logger.info("ALPR initialized.")
    return _cached_alpr

def read_plate(cropped_image_path):
    """Run ALPR on an image file path and return raw results."""
    alpr = _get_alpr()
    alpr_results = alpr.predict(cropped_image_path)
    return alpr_results

def read_plate_from_image(pil_image: Image.Image, tmp_dir: str = "tmp_crops") -> List[Dict[str, Any]]:
    """Run LPR on a PIL image crop and return list of plate result dicts."""
    os.makedirs(tmp_dir, exist_ok=True)

    with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False, dir=tmp_dir) as tmp_file:
        tmp_path = tmp_file.name
        pil_image.save(tmp_path, 'JPEG')

    try:
        alpr_results = read_plate(tmp_path)
        results = []
        for result in alpr_results:
            lpbbox = result.detection.bounding_box
            results.append({
                'text': result.ocr.text,
                'confidence': result.ocr.confidence,
                'bbox': (int(lpbbox.x1), int(lpbbox.y1), int(lpbbox.x2), int(lpbbox.y2))
            })
        return results
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
