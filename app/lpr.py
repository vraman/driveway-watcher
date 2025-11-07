import os
import sys
import json
from fast_alpr import ALPR

# Cache ALPR instance - initialization is expensive
_cached_alpr = None

def _get_alpr():
    """Get or create cached ALPR instance."""
    global _cached_alpr
    if _cached_alpr is None:
        print("Initializing ALPR (one-time setup)...")
        _cached_alpr = ALPR(
            detector_model="yolo-v9-t-256-license-plate-end2end",
            ocr_model="cct-xs-v1-global-model",
        )
        print("ALPR initialized.")
    return _cached_alpr

def read_plate(cropped_image_path):
    alpr = _get_alpr()
    # The "assets/test_image.png" can be found in repo root dir
    alpr_results = alpr.predict(cropped_image_path)
    return alpr_results
