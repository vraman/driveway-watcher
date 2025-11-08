#!/usr/bin/env python3
"""Test SF311 submitter without running the full pipeline."""
import cv2
import numpy as np
from app.sf311_submitter import SF311Submitter

# Create a test frame (simple image)
frame = np.zeros((720, 1280, 3), dtype=np.uint8)
cv2.putText(frame, "TEST FRAME", (400, 360), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 3)

# Initialize SF311 submitter (not headless so you can see the browser)
submitter = SF311Submitter(
    address="123 Example St",
    cross_street="2nd St",
    neighborhood="South Beach",
    contact_name="Vasu Raman",
    contact_email="vasumathi.raman@gmail.com",
    contact_phone="415-555-1234",
    cooldown_seconds=0.0,  # Disable cooldown for testing
    headless=False,  # Show browser
    session_password="driveway-watcher"
)

# Test submission
print("[Test] Starting SF311 form test...")
bbox = (100, 100, 400, 400)  # Test bounding box
track_id = 999  # Test vehicle ID

success = submitter.submit_report(
    track_id=track_id,
    bbox=bbox,
    frame=frame,
    make_model="White Toyota Camry",
    license_plate="TEST123",
    scene_description="Test submission - vehicle blocking driveway access"
)

if success:
    print("[Test] Form submission queued successfully")
else:
    print("[Test] Form submission failed")

# Wait for background thread to complete
print("[Test] Waiting for background thread to complete...")
print("[Test] Browser should be visible - watch what happens with the map pin...")
import time
time.sleep(90)  # Wait up to 90 seconds for form filling to complete

print("[Test] Test complete!")
