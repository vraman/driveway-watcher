#!/usr/bin/env python3
"""
Test script to simulate a vehicle parked in driveway.
Triggers email notification and creates approval request.
"""
import cv2
import numpy as np
import requests
import base64
from pathlib import Path

# Create a fake vehicle frame (test image)
def create_test_frame():
    """Create a test frame with vehicle annotation."""
    # Create a 1920x1080 frame
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    frame[:] = (40, 40, 40)  # Dark gray background

    # Draw a fake car (rectangle)
    car_bbox = (800, 400, 1100, 700)  # x1, y1, x2, y2
    cv2.rectangle(frame, (car_bbox[0], car_bbox[1]), (car_bbox[2], car_bbox[3]),
                  (0, 0, 255), 3)  # Red box for PARKED

    # Add text
    cv2.putText(frame, "TEST VEHICLE #999", (car_bbox[0], car_bbox[1] - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
    cv2.putText(frame, "Toyota Prius PARKED", (car_bbox[0], car_bbox[1] - 40),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)

    # Add timestamp
    cv2.putText(frame, "TEST - DRIVEWAY VIOLATION", (50, 50),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 2)

    return frame, car_bbox

# Main test
def test_driveway_alert():
    print("\n" + "="*70)
    print("Testing Driveway Alert System")
    print("="*70 + "\n")

    # Create test frame
    print("[Test] Creating test vehicle frame...")
    frame, bbox = create_test_frame()

    # Save test image
    test_image_path = Path("test_vehicle.jpg")
    cv2.imwrite(str(test_image_path), frame)
    print(f"[Test] Saved test image to {test_image_path}")

    # Encode to base64
    _, buffer = cv2.imencode('.jpg', frame)
    image_base64 = base64.b64encode(buffer).decode('utf-8')

    # Submit detection to API
    print("\n[Test] Submitting detection to API backend...")
    api_url = "http://localhost:8000"

    # Create detection data
    detection_data = {
        "vehicle_make_model": "Toyota Prius 2019 (TEST)",
        "license_plate": "TEST999",
        "scene_description": "Test vehicle blocking driveway - automated test",
        "timestamp": "2025-11-18T10:00:00Z",
        "bounding_box": {
            "x1": bbox[0],
            "y1": bbox[1],
            "x2": bbox[2],
            "y2": bbox[3]
        },
        "image_base64": image_base64,
        "raw_image_base64": image_base64
    }

    try:
        response = requests.post(
            f"{api_url}/api/detections",
            json=detection_data,
            timeout=10
        )

        if response.status_code == 200 or response.status_code == 201:
            result = response.json()
            detection_id = result.get('detection_id')
            print(f"[Test] ✅ Detection created: {detection_id}")
            print(f"[Test] Response: {result}")

            print("\n" + "="*70)
            print("TEST SUCCESSFUL")
            print("="*70)
            print("\nNext steps:")
            print("1. Check your email for the parking alert")
            print("2. Open the PWA and check the Approvals tab")
            print("3. Click 'Approve' and select 'File 311 Report'")
            print("4. Browser should open with pre-filled form")
            print("5. Review form and click Submit manually")
            print("\n")

            return detection_id
        else:
            print(f"[Test] ❌ Failed to submit detection: {response.status_code}")
            print(f"[Test] Response: {response.text}")
            return None

    except requests.exceptions.ConnectionError:
        print("[Test] ❌ Could not connect to API backend")
        print("[Test] Make sure the server is running at http://localhost:5000")
        return None
    except Exception as e:
        print(f"[Test] ❌ Error: {e}")
        return None

if __name__ == "__main__":
    test_driveway_alert()
