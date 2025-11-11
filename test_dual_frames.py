#!/usr/bin/env python3
"""
Test script to verify dual-frame system (annotated vs raw frames).
"""
import base64
import cv2
import numpy as np
import requests
from datetime import datetime

API_URL = "http://localhost:5000"

def create_test_frames():
    """Create test frames: one raw, one annotated."""
    # Create a simple test frame (640x480 blue background)
    raw_frame = np.zeros((480, 640, 3), dtype=np.uint8)
    raw_frame[:, :] = (100, 100, 50)  # Blue-ish background

    # Add some visual elements to simulate a scene
    cv2.rectangle(raw_frame, (200, 150), (440, 380), (180, 180, 200), -1)  # Car body
    cv2.rectangle(raw_frame, (220, 300), (280, 370), (50, 50, 50), -1)  # Wheel 1
    cv2.rectangle(raw_frame, (360, 300), (420, 370), (50, 50, 50), -1)  # Wheel 2

    # Add timestamp to raw frame
    cv2.putText(
        raw_frame,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        (10, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (255, 255, 255),
        1
    )

    # Create annotated frame (copy of raw + annotations)
    annotated_frame = raw_frame.copy()

    # Add bounding box (red)
    cv2.rectangle(annotated_frame, (190, 140), (450, 390), (0, 0, 255), 3)

    # Add label with background
    label = "Test Vehicle (White Toyota)"
    label_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)[0]
    cv2.rectangle(
        annotated_frame,
        (185, 110),
        (195 + label_size[0], 135),
        (0, 0, 255),
        -1
    )
    cv2.putText(
        annotated_frame,
        label,
        (190, 130),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (255, 255, 255),
        2
    )

    # Add confidence score
    cv2.putText(
        annotated_frame,
        "Confidence: 95%",
        (195, 410),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 255, 0),
        2
    )

    # Add license plate box
    cv2.rectangle(annotated_frame, (270, 340), (370, 370), (0, 255, 255), 2)
    cv2.putText(
        annotated_frame,
        "ABC1234",
        (275, 337),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (0, 255, 255),
        1
    )

    return raw_frame, annotated_frame

def encode_frame(frame):
    """Encode frame to base64 JPEG."""
    ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ret:
        raise RuntimeError("Failed to encode frame")
    return base64.b64encode(buffer).decode('utf-8')

def test_detection_submission():
    """Test submitting a detection with both frames."""
    print("[Test] Creating test frames...")
    raw_frame, annotated_frame = create_test_frames()

    # Save frames for visual inspection
    cv2.imwrite('/tmp/test_raw_frame.jpg', raw_frame)
    cv2.imwrite('/tmp/test_annotated_frame.jpg', annotated_frame)
    print("[Test] Saved frames to /tmp/test_raw_frame.jpg and /tmp/test_annotated_frame.jpg")

    print("[Test] Encoding frames to base64...")
    raw_base64 = encode_frame(raw_frame)
    annotated_base64 = encode_frame(annotated_frame)

    print(f"[Test] Raw frame size: {len(raw_base64)} bytes")
    print(f"[Test] Annotated frame size: {len(annotated_base64)} bytes")

    # Prepare detection payload
    payload = {
        "vehicle_make_model": "White Toyota Camry",
        "license_plate": "ABC1234",
        "scene_description": "TEST: White sedan parked in front of driveway entrance, blocking access.",
        "image_base64": annotated_base64,  # Annotated for UI
        "raw_image_base64": raw_base64,     # Raw for SF311
        "bounding_box": {
            "x1": 190,
            "y1": 140,
            "x2": 450,
            "y2": 390
        },
        "timestamp": datetime.utcnow().isoformat()
    }

    print(f"\n[Test] Submitting detection to {API_URL}/api/detections...")
    try:
        response = requests.post(
            f"{API_URL}/api/detections",
            json=payload,
            timeout=10
        )

        response.raise_for_status()
        data = response.json()

        detection_id = data.get("detection_id")
        print(f"[Test] ✅ Detection submitted successfully!")
        print(f"[Test] Detection ID: {detection_id}")
        print(f"[Test] Response: {data}")

        print("\n" + "="*60)
        print("TEST RESULTS:")
        print("="*60)
        print("✅ Both frames (raw + annotated) submitted successfully")
        print(f"✅ Detection ID: {detection_id}")
        print("\nWhat to check:")
        print("1. Open PWA at http://localhost:5000")
        print("2. Go to 'Approvals' tab")
        print("3. You should see the ANNOTATED frame (with red box and labels)")
        print("4. Approve the detection")
        print("5. Check SF311 submission uses the RAW frame (no annotations)")
        print("\nYou can also:")
        print("- View test frames at /tmp/test_raw_frame.jpg (no annotations)")
        print("- View test frames at /tmp/test_annotated_frame.jpg (with annotations)")
        print("="*60)

        return detection_id

    except requests.RequestException as e:
        print(f"[Test] ❌ Failed to submit detection: {e}")
        return None
    except Exception as e:
        print(f"[Test] ❌ Unexpected error: {e}")
        return None

if __name__ == "__main__":
    print("="*60)
    print("DUAL-FRAME TEST SCRIPT")
    print("="*60)
    print("This script tests the dual-frame system:")
    print("- Annotated frame (with boxes/labels) for approval UI")
    print("- Raw frame (clean, no annotations) for SF311 filing")
    print("="*60)
    print()

    detection_id = test_detection_submission()

    if detection_id:
        print(f"\n✅ Test completed successfully!")
        print(f"\nNext steps:")
        print(f"1. Check PWA approvals tab for detection {detection_id}")
        print(f"2. Verify annotated frame is shown in approval card")
        print(f"3. Approve and verify SF311 gets raw frame")
    else:
        print(f"\n❌ Test failed!")
