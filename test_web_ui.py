#!/usr/bin/env python3
"""
Test script to verify web UI setup without requiring RTSP camera.
Generates synthetic test frames with mock detections.
"""
import cv2
import numpy as np
import time
import threading
from app.frame_annotator import FrameAnnotator
import web_server

def generate_test_frames():
    """Generate synthetic frames with mock detections."""
    annotator = FrameAnnotator()
    frame_count = 0

    while True:
        # Create a synthetic frame (gradient background)
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        # Create gradient
        for y in range(1080):
            color = int(255 * y / 1080)
            frame[y, :] = [color // 3, color // 2, color]

        # Mock detections
        detections = [
            {
                'bbox': [100, 100, 400, 300],
                'cls_name': 'car',
                'confidence': 0.95
            },
            {
                'bbox': [500, 200, 800, 450],
                'cls_name': 'truck',
                'confidence': 0.88
            }
        ]

        # Mock vehicle results
        vehicle_results = [
            {
                'bbox': (100, 100, 400, 300),
                'make_model': 'Toyota Camry (2020)',
                'lpr': [
                    {
                        'text': '7ABC123',
                        'confidence': 0.92,
                        'bbox': (150, 250, 250, 290)
                    }
                ]
            },
            {
                'bbox': (500, 200, 800, 450),
                'make_model': 'Ford F-150 (2019)',
                'lpr': []
            }
        ]

        # Scene description
        scene_description = f"Test frame #{frame_count}: Parking lot with multiple vehicles visible. Clear weather conditions."

        # Annotate frame
        annotated = annotator.annotate_frame(
            frame=frame,
            detections=detections,
            vehicle_results=vehicle_results,
            scene_description=scene_description
        )

        # Add timestamp
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        cv2.putText(annotated, f"TEST MODE - {timestamp}", (10, 1050),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

        # Push to web server queue
        try:
            web_server.annotated_frame_queue.put_nowait(annotated)
        except Exception:
            try:
                web_server.annotated_frame_queue.get_nowait()
                web_server.annotated_frame_queue.put_nowait(annotated)
            except:
                pass

        frame_count += 1
        time.sleep(0.2)  # 5 FPS


if __name__ == "__main__":
    print("=" * 70)
    print("🧪 DRIVEWAY VISION - WEB UI TEST MODE")
    print("=" * 70)
    print("This test generates synthetic frames to verify the web interface.")
    print("No RTSP camera or AI models required.\n")

    # Start frame generator
    generator_thread = threading.Thread(target=generate_test_frames, daemon=True)
    generator_thread.start()

    print("✅ Frame generator started")
    print("🌐 Starting web server...\n")

    # Start web server
    web_server.run_server(debug=False)
