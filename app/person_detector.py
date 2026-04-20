"""
Person detection and tracking - detects when people appear in the driveway.

Tracks people and logs them to history (one entry per track).
"""
from typing import Dict, List, Optional, Any
import logging
import time
import uuid
from app.polygon import is_over_driveway

logger = logging.getLogger(__name__)


class PersonDetector:
    """Detects and tracks people."""

    def __init__(
        self,
        detection_callback: Optional[Any] = None,
        email_notifier: Optional[Any] = None
    ):
        """
        Initialize person detector.

        Args:
            detection_callback: Optional callback for tracking detections
            email_notifier: Optional EmailNotifier for alerts
        """
        self.detection_callback = detection_callback
        self.email_notifier = email_notifier
        self.session_id = str(uuid.uuid4())[:8]  # Unique session ID
        self.tracked_people: set = set()  # Track which people we've logged (session_track_id)
        self.last_seen: Dict[int, float] = {}  # track_id -> last_seen_time

    def update(
        self,
        detections: List[Dict[str, Any]],
        frame: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Update person detector with new frame detections.

        Args:
            detections: List of person detections with track_id and bbox
            frame: Optional current frame for thumbnails

        Returns:
            Dict with detection status
        """
        current_track_ids = set()
        newly_detected = []

        for det in detections:
            track_id = det.get('track_id')
            if track_id is None:
                # ByteTrack hasn't assigned an ID yet (needs a few frames)
                # Skip until track is established
                continue

            current_track_ids.add(track_id)
            bbox = det.get('bbox')
            if bbox is None:
                continue

            self.last_seen[track_id] = time.time()

            # Track new people (one detection per track)
            # Use session_id + track_id to avoid duplicates across pipeline restarts
            session_track_id = f"{self.session_id}_{track_id}"
            if session_track_id not in self.tracked_people:
                over_driveway = is_over_driveway(bbox)
                location = "driveway" if over_driveway else "street"

                if self.detection_callback:
                    self.detection_callback(
                        vehicle_type="Person",
                        make_model="",
                        license_plate="",
                        location=location,
                        status="DETECTED",
                        frame=frame,
                        track_id=track_id,
                        session_id=self.session_id,
                        bbox=bbox
                    )

                self.tracked_people.add(session_track_id)
                newly_detected.append({
                    'track_id': track_id,
                    'bbox': bbox,
                    'location': location
                })
                logger.info(f"[Person] 🚶 New person #{track_id} detected ({location}) [session: {self.session_id}]")

        # Clean up old tracks
        self._cleanup_old_tracks(current_track_ids)

        return {
            'newly_detected': newly_detected
        }

    def _cleanup_old_tracks(self, current_track_ids: set):
        """Remove tracks that haven't been seen recently."""
        to_remove = []
        current_time = time.time()

        for track_id in list(self.last_seen.keys()):
            if track_id not in current_track_ids:
                time_since_seen = current_time - self.last_seen[track_id]
                if time_since_seen > 5.0:  # 5 seconds
                    to_remove.append(track_id)

        for track_id in to_remove:
            del self.last_seen[track_id]
            session_track_id = f"{self.session_id}_{track_id}"
            if session_track_id in self.tracked_people:
                self.tracked_people.remove(session_track_id)
