# yolo.py
from ultralytics import YOLO

model = YOLO("yolov8n.pt")

def detect_objects(frame):
    """
    Returns list of dicts:
    {'bbox': [x1,y1,x2,y2], 'cls_id': int, 'cls_name': str}
    """
    results = model(frame)
    objects = []
    class_names = results[0].names

    for i, box in enumerate(results[0].boxes):
        cls_id = int(box.cls[0])
        cls_name = class_names[cls_id]
        bbox = box.xyxy[0].tolist()  # [x1, y1, x2, y2]
        objects.append({'bbox': bbox, 'cls_id': cls_id, 'cls_name': cls_name})

    return objects
