"""
Object tracking module using YOLO's built-in ByteTrack tracker.

Provides persistent track IDs for detected objects across frames.
"""
from typing import List, Dict, Any, Optional
from ultralytics import YOLO
import time

# Module-level YOLO model with tracking
_model = None

def get_tracker():
    """Get or initialize the YOLO tracker (module-level singleton)."""
    global _model
    if _model is None:
        _model = YOLO("yolov8n.pt")
    return _model


def track_objects(frame, persist=True, tracker="bytetrack.yaml", classes=None):
    """
    Track objects with persistent IDs using ByteTrack.

    Args:
        frame: Input frame (numpy array, BGR format)
        persist: Whether to maintain track state across calls
        tracker: Tracker config ("bytetrack.yaml" or "botsort.yaml")
        classes: Optional list of class IDs or names to track (e.g., [2, 5, 7] or ["car", "bus", "truck"])

    Returns:
        List of dicts with keys:
        - bbox: [x1, y1, x2, y2]
        - cls_id: int
        - cls_name: str
        - confidence: float
        - track_id: int or None
    """
    model = get_tracker()
    results = model.track(frame, persist=persist, tracker=tracker, verbose=False, classes=classes)

    objects = []
    class_names = results[0].names

    if results[0].boxes.id is None:
        # No tracks yet, return detections without IDs
        for box in results[0].boxes:
            cls_id = int(box.cls[0])
            cls_name = class_names[cls_id]
            bbox = box.xyxy[0].tolist()
            confidence = float(box.conf[0]) if hasattr(box, 'conf') and len(box.conf) > 0 else 1.0
            objects.append({
                'bbox': bbox,
                'cls_id': cls_id,
                'cls_name': cls_name,
                'confidence': confidence,
                'track_id': None
            })
        return objects

    # Extract tracks with IDs
    for box in results[0].boxes:
        cls_id = int(box.cls[0])
        cls_name = class_names[cls_id]
        bbox = box.xyxy[0].tolist()
        confidence = float(box.conf[0]) if hasattr(box, 'conf') and len(box.conf) > 0 else 1.0
        track_id = int(box.id[0]) if box.id is not None else None

        objects.append({
            'bbox': bbox,
            'cls_id': cls_id,
            'cls_name': cls_name,
            'confidence': confidence,
            'track_id': track_id
        })

    return objects


class VehicleResultCache:
    """
    Cache for vehicle processing results (make/model, LPR) indexed by track ID.

    Stores results by track ID and expires them after a timeout period.
    """

    def __init__(self, expiry_seconds: float = 60.0):
        """
        Initialize cache.

        Args:
            expiry_seconds: How long to keep cached results before expiring
        """
        self.expiry_seconds = expiry_seconds
        self.cache: Dict[int, Dict[str, Any]] = {}
        self.timestamps: Dict[int, float] = {}

    def get(self, track_id: int) -> Optional[Dict[str, Any]]:
        """
        Get cached result for a track ID.

        Args:
            track_id: Track ID to lookup

        Returns:
            Cached result dict or None if not found/expired
        """
        if track_id not in self.cache:
            return None

        # Check if expired
        age = time.time() - self.timestamps[track_id]
        if age > self.expiry_seconds:
            self._remove(track_id)
            return None

        return self.cache[track_id]

    def set(self, track_id: int, result: Dict[str, Any]):
        """
        Store result for a track ID.

        Args:
            track_id: Track ID
            result: Result dict with make_model and lpr keys
        """
        self.cache[track_id] = result
        self.timestamps[track_id] = time.time()

    def has(self, track_id: int) -> bool:
        """Check if track ID has valid cached result."""
        return self.get(track_id) is not None

    def _remove(self, track_id: int):
        """Remove track ID from cache."""
        self.cache.pop(track_id, None)
        self.timestamps.pop(track_id, None)

    def cleanup_expired(self):
        """Remove all expired entries from cache."""
        now = time.time()
        expired_ids = [
            track_id for track_id, timestamp in self.timestamps.items()
            if now - timestamp > self.expiry_seconds
        ]
        for track_id in expired_ids:
            self._remove(track_id)

    def clear(self):
        """Clear all cached results."""
        self.cache.clear()
        self.timestamps.clear()

    def stats(self) -> Dict[str, int]:
        """Get cache statistics."""
        self.cleanup_expired()
        return {
            'size': len(self.cache),
            'track_ids': list(self.cache.keys())
        }
