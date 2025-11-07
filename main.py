from app.camera import get_camera_stream
from app.yolo import detect_objects
from app.polygon import is_over_driveway, driveway_poly
from app.lpr import read_plate
from app.make_model import classify_vehicle
import cv2
from shapely.geometry import box as shapely_box
import numpy as np
from PIL import Image
            

VEHICLE_CLASSES = ["car", "truck", "bus", "motorbike"]

# Use mock image
cap = get_camera_stream(mock_image="parked.jpg")

for i, frame in enumerate(cap):
    if frame is None:
        continue

    # Draw driveway polygon on frame
    pts = np.array(driveway_poly.exterior.coords, np.int32)
    pts = pts.reshape((-1, 1, 2))
    cv2.polylines(frame, [pts], isClosed=True, color=(0, 255, 0), thickness=2)

    objects = detect_objects(frame)
    if not objects:
        print("No objects detected")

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

            # Assuming 'frame' is your current image and 'results' is the list of ALPRResult objects
            for result in alpr_results:
                # ALPR bounding box relative to the vehicle_crop
                lpbbox = result.detection.bounding_box
                lx1 = int(lpbbox.x1) + vx1
                ly1 = int(lpbbox.y1) + vy1
                lx2 = int(lpbbox.x2) + vx1
                ly2 = int(lpbbox.y2) + vy1

                # Draw rectangle around the license plate
                cv2.rectangle(frame, (lx1, ly1), (lx2, ly2), color=(0, 255, 0), thickness=2)

                # Draw OCR text
                plate_text = result.ocr.text
                confidence = result.ocr.confidence
                display_text = f"{plate_text} ({confidence:.2f})"
                text_x, text_y = lx1, max(ly1 - 10, 0)

                cv2.putText(
                    frame, display_text, (text_x, text_y),
                    fontFace=cv2.FONT_HERSHEY_SIMPLEX,
                    fontScale=0.6,
                    color=(0, 255, 0),
                    thickness=2
                )

                print(f"Detected vehicle at driveway: {plate_text}")

            # Annotate frame
            cv2.rectangle(frame, (vx1, vy1), (vx2, vy2), (0,0,255), 2)
            
            # Suppose 'vehicle_crop' is your YOLO-detected crop (NumPy array)
            vehicle_img = Image.fromarray(cv2.cvtColor(vehicle_crop, cv2.COLOR_BGR2RGB))

            make_model_label = classify_vehicle(vehicle_img)
            print("Detected vehicle make/model:", make_model_label)

            # Optionally annotate frame
            cv2.putText(
                frame,
                make_model_label,
                (vx1, max(vy1 - 30, 0)),  # above vehicle bbox
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (255, 0, 0),
                2
            )

    # Save annotated image
    cv2.imwrite("annotated_frame.jpg", frame)
    print("Annotated image saved as 'annotated_frame.jpg'")

    # Stop after 1 iteration for testing
    if i >= 0:
        break
