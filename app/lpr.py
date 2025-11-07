import os
import sys
import json
from fast_alpr import ALPR

def read_plate(cropped_image_path):
    alpr = ALPR(
        detector_model="yolo-v9-t-256-license-plate-end2end",
        ocr_model="cct-xs-v1-global-model",
    )

    # The "assets/test_image.png" can be found in repo root dir
    alpr_results = alpr.predict(cropped_image_path)
    return alpr_results
