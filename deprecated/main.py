from app.camera import get_camera_stream
from app.yolo import detect_objects
from app.polygon import is_over_driveway, driveway_poly
from app.lpr import read_plate
from app.make_model import classify_vehicle  
from app.scene import describe_scene_blip, describe_scene_gemma

import cv2
from shapely.geometry import box as shapely_box
import numpy as np
from PIL import Image

VEHICLE_CLASSES = ["car", "truck", "bus", "motorbike"]

# Use mock image
# cap = get_camera_stream(mock_image="parked_tesla.jpg")
cap = get_camera_stream(rtsp_url="rtsp://REDACTED:REDACTED@your-camera-ip:554/stream1")

for i, frame in enumerate(cap):
    if frame is None:
        continue

    # --- Detect objects ---
    objects = detect_objects(frame)
    yolo_summary = []
    for obj in objects:
        cls_name = obj['cls_name']
        bbox = obj['bbox']
        x1, y1, x2, y2 = map(int, bbox)
        yolo_summary.append(f"{cls_name} at [{x1},{y1},{x2},{y2}]")

    # --- Create prompt for Gemma ---
    if yolo_summary:
        prompt = (
            "You are a scene description assistant. "
            "Pay attention to vehicles, people, and environment. "
            "Here are the detected objects:\n" +
            "\n".join(yolo_summary) +
            "\nDescribe the scene based on these objects in a clear and structured manner."
        )
    else:
        prompt = "Describe the scene in the image. There are no detected objects."

    # --- Run Gemma ---
    caption = describe_scene_gemma(frame, prompt=prompt)
    # caption = describe_scene_blip(frame)
    print("Scene description:", caption)

    # Draw driveway polygon on frame
    pts = np.array(driveway_poly.exterior.coords, np.int32)
    pts = pts.reshape((-1, 1, 2))
    cv2.polylines(frame, [pts], isClosed=True, color=(0, 255, 0), thickness=2)

    for obj in objects:
        if obj['cls_name'] not in VEHICLE_CLASSES:
            continue  # skip non-vehicles

        bbox = obj['bbox']
        if is_over_driveway(bbox):
            vx1, vy1, vx2, vy2 = map(int, bbox)
            vehicle_crop = frame[vy1:vy2, vx1:vx2].copy()

            # Run LPR only on vehicles
            cv2.imwrite("temp_vehicle.jpg", vehicle_crop)
            alpr_results = read_plate("temp_vehicle.jpg")

            for result in alpr_results:
                lpbbox = result.detection.bounding_box
                lx1 = int(lpbbox.x1) + vx1
                ly1 = int(lpbbox.y1) + vy1
                lx2 = int(lpbbox.x2) + vx1
                ly2 = int(lpbbox.y2) + vy1

                cv2.rectangle(frame, (lx1, ly1), (lx2, ly2), color=(0, 255, 0), thickness=2)
                plate_text = result.ocr.text
                confidence = result.ocr.confidence
                display_text = f"{plate_text} ({confidence:.2f})"
                text_x, text_y = lx1, max(ly1 - 10, 0)
                cv2.putText(frame, display_text, (text_x, text_y),
                            fontFace=cv2.FONT_HERSHEY_SIMPLEX,
                            fontScale=0.6, color=(0, 255, 0), thickness=2)
                print(f"Detected vehicle at driveway: {plate_text}")

            # Annotate vehicle bbox
            cv2.rectangle(frame, (vx1, vy1), (vx2, vy2), (0, 0, 255), 2)

            # Classify vehicle
            vehicle_img = Image.fromarray(cv2.cvtColor(vehicle_crop, cv2.COLOR_BGR2RGB))
            make_model_label = classify_vehicle(vehicle_img)
            print("Detected vehicle make/model:", make_model_label)

            cv2.putText(frame, make_model_label, (vx1, max(vy1 - 30, 0)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 0), 2)

    # Save annotated image
    cv2.imwrite("annotated_frame.jpg", frame)
    print("Annotated image saved as 'annotated_frame.jpg'")

    if i >= 0:  # Stop after 1 iteration for testing
        break
