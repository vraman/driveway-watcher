"""
Dog detection and tracking - detects when dogs stop to pee/poo.

Tracks dog movement and detects when they stop moving (similar to vehicle parking logic).
"""
from typing import Dict, List, Optional, Tuple, Any
import logging
import time
import numpy as np
import uuid
from app.polygon import is_over_driveway

logger = logging.getLogger(__name__)


class DogTrackState:
    """State for a single tracked dog."""

    def __init__(self, track_id: int):
        self.track_id = track_id
        self.positions: List[Tuple[float, float]] = []  # (center_x, center_y) history
        self.timestamps: List[float] = []
        self.first_seen = time.time()
        self.last_seen = time.time()
        self.state: str = 'MOVING'  # Current state: 'MOVING' or 'STOPPED'
        self.stopped_start_time: Optional[float] = None
        self.max_history = 30  # Keep last 30 positions

    def update_position(self, bbox: Tuple[int, int, int, int]):
        """Update dog position from bounding box."""
        x1, y1, x2, y2 = bbox
        center_x = (x1 + x2) / 2
        center_y = (y1 + y2) / 2

        self.positions.append((center_x, center_y))
        self.timestamps.append(time.time())
        self.last_seen = time.time()

        # Keep only recent history
        if len(self.positions) > self.max_history:
            self.positions.pop(0)
            self.timestamps.pop(0)

    def get_motion_variance(self, window: int = 10) -> float:
        """Calculate position variance over recent frames."""
        if len(self.positions) < 2:
            return float('inf')

        recent_positions = self.positions[-min(window, len(self.positions)):]
        if len(recent_positions) < 2:
            return float('inf')

        x_coords = [p[0] for p in recent_positions]
        y_coords = [p[1] for p in recent_positions]

        x_var = np.var(x_coords)
        y_var = np.var(y_coords)

        return (x_var + y_var) / 2

    def get_average_speed(self, window: int = 10) -> float:
        """Calculate average speed (pixels/second) over recent frames."""
        if len(self.positions) < 2:
            return 0.0

        recent_positions = self.positions[-min(window, len(self.positions)):]
        recent_times = self.timestamps[-min(window, len(self.timestamps)):]

        if len(recent_positions) < 2:
            return 0.0

        total_distance = 0.0
        for i in range(1, len(recent_positions)):
            dx = recent_positions[i][0] - recent_positions[i-1][0]
            dy = recent_positions[i][1] - recent_positions[i-1][1]
            distance = np.sqrt(dx**2 + dy**2)
            total_distance += distance

        total_time = recent_times[-1] - recent_times[0]
        if total_time == 0:
            return 0.0

        return total_distance / total_time

    def time_stationary(self) -> float:
        """Get how long the dog has been stopped."""
        if self.stopped_start_time is None:
            return 0.0
        return time.time() - self.stopped_start_time


class DogDetector:
    """Detects when dogs stop moving (potentially to pee/poo)."""

    def __init__(
        self,
        motion_threshold: float = 50.0,   # pixels^2 variance threshold
        speed_threshold: float = 5.0,     # pixels/second threshold
        stationary_duration: float = 2.0,  # seconds to confirm stopped
        min_tracking_duration: float = 1.0,  # minimum tracking before checking
        email_notifier: Optional[Any] = None,
        detection_callback: Optional[Any] = None
    ):
        """
        Initialize dog detector.

        Args:
            motion_threshold: Maximum variance to consider stationary
            speed_threshold: Maximum speed to consider stationary
            stationary_duration: How long dog must be still to be "stopped"
            min_tracking_duration: Minimum time to track before detecting
            email_notifier: Optional EmailNotifier for alerts
            detection_callback: Optional callback for tracking detections
        """
        self.motion_threshold = motion_threshold
        self.speed_threshold = speed_threshold
        self.stationary_duration = stationary_duration
        self.min_tracking_duration = min_tracking_duration
        self.email_notifier = email_notifier
        self.detection_callback = detection_callback

        self.tracks: Dict[int, DogTrackState] = {}
        self.stopped_events: List[Dict[str, Any]] = []
        self.session_id = str(uuid.uuid4())[:8]  # Unique session ID
        self.tracked_dogs: set = set()  # Track which dogs we've logged (session_track_id)

    def update(
        self,
        detections: List[Dict[str, Any]],
        frame: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Update dog detector with new frame detections.

        Args:
            detections: List of dog detections with track_id and bbox
            frame: Optional current frame for thumbnails

        Returns:
            Dict with detection status and events
        """
        current_track_ids = set()
        newly_stopped = []
        currently_stopped = []

        for det in detections:
            track_id = det.get('track_id')
            if track_id is None:
                continue

            current_track_ids.add(track_id)
            bbox = det.get('bbox')
            if bbox is None:
                continue

            # Get or create track state
            if track_id not in self.tracks:
                self.tracks[track_id] = DogTrackState(track_id)

            track = self.tracks[track_id]
            track.update_position(tuple(map(int, bbox)))

            # Track new dogs after a few frames
            # Use session_id + track_id to avoid duplicates across pipeline restarts
            session_track_id = f"{self.session_id}_{track_id}"
            if session_track_id not in self.tracked_dogs and len(track.positions) >= 5:
                over_driveway = is_over_driveway(bbox)
                location = "driveway" if over_driveway else "street"

                if self.detection_callback:
                    self.detection_callback(
                        vehicle_type="Dog",
                        make_model="",
                        license_plate="",
                        location=location,
                        status="DETECTED",
                        frame=frame,
                        track_id=track_id,
                        session_id=self.session_id,
                        bbox=bbox
                    )

                self.tracked_dogs.add(session_track_id)
                logger.info(f"[Dog] 🐕 New dog #{track_id} detected ({location}) [session: {self.session_id}]")

            # Check if dog is stopped
            stopped_status = self._check_stopped_status(track)
            state = stopped_status['state']
            prev_state = track.state

            if prev_state != state:
                logger.info(f"[Dog] 🔄 Dog #{track_id} state transition: {prev_state} → {state}")

            track.state = state

            if state == 'STOPPED':
                currently_stopped.append({
                    'track_id': track_id,
                    'duration': track.time_stationary(),
                    'bbox': bbox,
                    'state': state
                })

                # Check if newly stopped
                if prev_state != 'STOPPED':
                    track.stopped_start_time = time.time()
                    event = {
                        'track_id': track_id,
                        'timestamp': track.stopped_start_time,
                        'bbox': bbox
                    }
                    newly_stopped.append(event)
                    self.stopped_events.append(event)

                    over_driveway = is_over_driveway(bbox)
                    location = "driveway" if over_driveway else "street"

                    logger.info(f"[Dog] 💩 Dog #{track_id} STOPPED ({location})")

                    # Update detection status to STOPPED
                    if self.detection_callback:
                        self.detection_callback(
                            vehicle_type="Dog",
                            make_model="",
                            license_plate="",
                            location=location,
                            status="STOPPED",
                            frame=frame,
                            track_id=track_id,
                            session_id=self.session_id,
                            bbox=bbox
                        )

                    # Send notification if stopped in driveway
                    if over_driveway and self.email_notifier:
                        logger.info(f"[Dog] 🚨 Dog #{track_id} stopped in driveway - sending notification")
                        self.email_notifier.send_notification(
                            track_id=track_id,
                            state='DOG_STOPPED',
                            bbox=bbox,
                            frame=frame,
                            scene_description=f"Dog stopped in driveway (potentially using bathroom)"
                        )
            else:  # MOVING
                if prev_state == 'STOPPED':
                    duration = track.time_stationary()
                    logger.info(f"[Dog] 🐕 Dog #{track_id} started moving after {duration:.1f}s")
                track.stopped_start_time = None

        # Clean up old tracks
        self._cleanup_old_tracks(current_track_ids)

        return {
            'newly_stopped': newly_stopped,
            'currently_stopped': currently_stopped
        }

    def _check_stopped_status(self, track: DogTrackState) -> Dict[str, Any]:
        """Check if dog is stopped (stationary)."""
        # Need minimum tracking duration
        tracking_duration = time.time() - track.first_seen
        if tracking_duration < self.min_tracking_duration:
            return {'state': 'MOVING', 'confidence': 0.0}

        # Check motion metrics
        motion_variance = track.get_motion_variance(window=10)
        avg_speed = track.get_average_speed(window=10)
        stationary_time = track.time_stationary()

        # Dog is stopped if low motion AND low speed AND stopped long enough
        is_stopped = (
            motion_variance < self.motion_threshold and
            avg_speed < self.speed_threshold and
            stationary_time >= self.stationary_duration
        )

        if is_stopped:
            return {'state': 'STOPPED', 'confidence': 0.9}
        else:
            return {'state': 'MOVING', 'confidence': 0.5}

    def _cleanup_old_tracks(self, current_track_ids: set):
        """Remove tracks that haven't been seen recently."""
        to_remove = []
        current_time = time.time()

        for track_id, track in self.tracks.items():
            if track_id not in current_track_ids:
                time_since_seen = current_time - track.last_seen
                if time_since_seen > 5.0:  # 5 seconds
                    to_remove.append(track_id)

        for track_id in to_remove:
            del self.tracks[track_id]
            session_track_id = f"{self.session_id}_{track_id}"
            if session_track_id in self.tracked_dogs:
                self.tracked_dogs.remove(session_track_id)
