"""
Parking detection using motion heuristics and scene description analysis.

Combines:
- Motion tracking: Detects vehicles that have stopped moving
- Scene description: Confirms parking context from Gemma descriptions
- Gemma classification: Direct parking status classification from vision model
"""
from typing import Dict, List, Optional, Tuple, Any
import logging
import time
import numpy as np
import re
import uuid
from app.polygon import is_over_driveway
from app.email_notifier import EmailNotifier
from app.sf311_submitter import SF311Submitter

logger = logging.getLogger(__name__)


class VehicleTrackState:
    """State for a single tracked vehicle."""

    def __init__(self, track_id: int):
        self.track_id = track_id
        self.positions: List[Tuple[float, float]] = []  # (center_x, center_y) history
        self.timestamps: List[float] = []
        self.first_seen = time.time()
        self.last_seen = time.time()
        self.state: str = 'MOVING'  # Current state: 'MOVING', 'PARKING', or 'PARKED'
        self.parking_start_time: Optional[float] = None
        self.max_history = 30  # Keep last 30 positions (~6 seconds at 5 FPS)
        self.gemma_classifications: List[str] = []  # Recent Gemma classifications
        self.max_gemma_history = 5  # Keep last 5 Gemma classifications for smoothing

    @property
    def is_parked(self) -> bool:
        """Backward compatibility property."""
        return self.state == 'PARKED'

    def update_position(self, bbox: Tuple[int, int, int, int]):
        """Update vehicle position from bounding box."""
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
        """
        Calculate position variance over recent frames.
        Lower variance = less movement.

        Args:
            window: Number of recent frames to analyze

        Returns:
            Average variance in x and y positions (pixels)
        """
        if len(self.positions) < 2:
            return float('inf')  # Not enough data

        recent_positions = self.positions[-min(window, len(self.positions)):]

        if len(recent_positions) < 2:
            return float('inf')

        x_coords = [p[0] for p in recent_positions]
        y_coords = [p[1] for p in recent_positions]

        x_var = np.var(x_coords)
        y_var = np.var(y_coords)

        return (x_var + y_var) / 2

    def get_average_speed(self, window: int = 10) -> float:
        """
        Calculate average speed (pixels/second) over recent frames.

        Args:
            window: Number of recent frames to analyze

        Returns:
            Average speed in pixels per second
        """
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

    def get_speed_trend(self, window: int = 10) -> float:
        """
        Calculate speed trend (acceleration/deceleration).
        Positive = accelerating, Negative = decelerating, Near 0 = constant speed

        Args:
            window: Number of recent frames to analyze

        Returns:
            Speed change rate (pixels/second²)
        """
        if len(self.positions) < 3:
            return 0.0

        recent_positions = self.positions[-min(window, len(self.positions)):]
        recent_times = self.timestamps[-min(window, len(self.timestamps)):]

        if len(recent_positions) < 3:
            return 0.0

        # Calculate instantaneous speeds
        speeds = []
        for i in range(1, len(recent_positions)):
            dx = recent_positions[i][0] - recent_positions[i-1][0]
            dy = recent_positions[i][1] - recent_positions[i-1][1]
            distance = np.sqrt(dx**2 + dy**2)
            dt = recent_times[i] - recent_times[i-1]
            if dt > 0:
                speeds.append(distance / dt)

        if len(speeds) < 2:
            return 0.0

        # Linear regression on speeds to get trend
        # Positive slope = accelerating, negative = decelerating
        x = np.arange(len(speeds))
        slope = np.polyfit(x, speeds, 1)[0]

        return slope

    def add_gemma_classification(self, classification: str):
        """
        Add a new Gemma classification to history.

        Args:
            classification: One of 'PARKED', 'PARKING', or 'MOVING'
        """
        self.gemma_classifications.append(classification)

        # Keep only recent history
        if len(self.gemma_classifications) > self.max_gemma_history:
            self.gemma_classifications.pop(0)

    def get_smoothed_gemma_classification(self) -> Optional[str]:
        """
        Get smoothed Gemma classification using majority vote.

        This provides hysteresis by requiring consistent classifications
        over multiple frames before accepting state changes.

        Returns:
            Most common classification in recent history, or None if no history
        """
        if not self.gemma_classifications:
            return None

        # Count occurrences
        counts = {}
        for cls in self.gemma_classifications:
            counts[cls] = counts.get(cls, 0) + 1

        # Return most common (majority vote)
        return max(counts, key=counts.get)

    def time_stationary(self) -> float:
        """Get how long vehicle has been stationary (seconds)."""
        if self.parking_start_time is None:
            return 0.0
        return time.time() - self.parking_start_time

    def time_tracked(self) -> float:
        """Get how long vehicle has been tracked (seconds)."""
        return time.time() - self.first_seen


def parse_gemma_parking_classification(scene_description: Optional[str]) -> Dict[int, str]:
    """
    Parse Gemma's parking classification from scene description.

    Expected format:
        Vehicle #1: PARKED (reason)
        Vehicle #2: PARKING (reason)
        Vehicle #3: MOVING (reason)
        Scene: description

    Args:
        scene_description: Scene description from Gemma

    Returns:
        Dict mapping track_id -> 'PARKED', 'PARKING', or 'MOVING'
    """
    classifications = {}
    if not scene_description:
        return classifications

    # Look for patterns like "Vehicle #1: PARKED", "Vehicle #2: PARKING", or "Vehicle #3: MOVING"
    pattern = r'Vehicle\s+#(\d+):\s*(PARKED|PARKING|MOVING)'
    matches = re.finditer(pattern, scene_description, re.IGNORECASE)

    for match in matches:
        track_id = int(match.group(1))
        status = match.group(2).upper()
        classifications[track_id] = status
        logger.info(f"[Gemma] Vehicle #{track_id} classified as {status}")

    return classifications


class ParkingDetector:
    """
    Detects parked vehicles using motion heuristics and scene descriptions.
    """

    def __init__(
        self,
        motion_threshold: float = 50.0,      # pixels^2 variance threshold
        speed_threshold: float = 10.0,        # pixels/second threshold
        stationary_duration: float = 3.0,     # seconds to confirm parking
        min_tracking_duration: float = 2.0,   # minimum tracking time before checking
        parking_keywords: Optional[List[str]] = None,
        gemma_weight: float = 0.4,            # Weight for Gemma classification (0-1)
        hysteresis_factor: float = 2.0,       # Multiplier for unparking thresholds
        email_notifier: Optional[EmailNotifier] = None,  # Email notifier for driveway alerts
        sf311_submitter: Optional[SF311Submitter] = None,  # SF311 submitter for automated reporting
        detection_callback: Optional[Any] = None  # Callback function for detection tracking
    ):
        """
        Initialize parking detector.

        Args:
            motion_threshold: Maximum variance to consider stationary (pixels^2)
            speed_threshold: Maximum speed to consider stationary (pixels/second)
            stationary_duration: How long vehicle must be still to be "parked"
            min_tracking_duration: Minimum time to track before detecting parking
            parking_keywords: Keywords in scene description that indicate parking
            gemma_weight: How much to weight Gemma's classification (0=ignore, 1=full trust)
            hysteresis_factor: Multiplier for thresholds when unparking (prevents flicker)
            email_notifier: Optional EmailNotifier instance for sending alerts
            sf311_submitter: Optional SF311Submitter instance for automated reporting
            detection_callback: Optional callback function(vehicle_type, make_model, license_plate, location, status)
        """
        self.motion_threshold = motion_threshold
        self.speed_threshold = speed_threshold
        self.stationary_duration = stationary_duration
        self.min_tracking_duration = min_tracking_duration
        self.gemma_weight = gemma_weight
        self.hysteresis_factor = hysteresis_factor
        self.email_notifier = email_notifier
        self.sf311_submitter = sf311_submitter
        self.detection_callback = detection_callback

        self.parking_keywords = parking_keywords or [
            'parked', 'parking', 'stationary', 'stopped',
            'idle', 'waiting', 'driveway'
        ]

        self.tracks: Dict[int, VehicleTrackState] = {}
        self.parking_events: List[Dict[str, Any]] = []  # Log of parking events
        self.gemma_classifications: Dict[int, str] = {}  # Cache Gemma classifications
        self.session_id = str(uuid.uuid4())[:8]  # Unique session ID to avoid track_id collisions
        self.tracked_vehicles: set = set()  # Track which vehicles we've already logged to history (session_track_id)

    def update(
        self,
        detections: List[Dict[str, Any]],
        scene_description: Optional[str] = None,
        frame: Optional[Any] = None,
        vehicle_results: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """
        Update parking detector with new frame detections.

        Args:
            detections: List of vehicle detections with track_id and bbox
            scene_description: Optional scene description from Gemma
            frame: Optional current frame (for email attachments)
            vehicle_results: Optional list with make/model and LPR data per vehicle

        Returns:
            Dict with parking status and events
        """
        current_track_ids = set()
        newly_parked = []
        currently_parked = []

        # Parse Gemma's parking classifications if available
        if scene_description:
            new_classifications = parse_gemma_parking_classification(scene_description)
            if new_classifications:
                self.gemma_classifications.update(new_classifications)

        # Update tracked vehicles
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
                self.tracks[track_id] = VehicleTrackState(track_id)

            track = self.tracks[track_id]
            track.update_position(tuple(map(int, bbox)))

            # Check parking status (pass Gemma classification)
            gemma_status = self.gemma_classifications.get(track_id)
            parking_status = self._check_parking_status(track, gemma_status)

            # Debug: log motion metrics for parked vehicles
            if parking_status['state'] == 'PARKED' or track.state == 'PARKED':
                logger.info(f"[Parking] 📊 Vehicle #{track_id}: var={parking_status.get('motion_variance', 0):.1f}, "
                      f"speed={parking_status.get('avg_speed', 0):.1f}, "
                      f"duration={parking_status.get('stationary_duration', 0):.1f}s, "
                      f"gemma={gemma_status}")

            state = parking_status['state']  # 'MOVING', 'PARKING', or 'PARKED'
            prev_state = track.state

            # Debug: log state transitions
            if prev_state != state:
                logger.info(f"[Parking] 🔄 Vehicle #{track_id} state transition: {prev_state} → {state}")

            # Track new vehicles and add initial detection with correct state
            # Use session_id + track_id to avoid duplicates across pipeline restarts
            session_track_id = f"{self.session_id}_{track_id}"
            if session_track_id not in self.tracked_vehicles and len(track.positions) >= 10:
                # Extract vehicle data
                make_model = None
                license_plate = None
                if vehicle_results:
                    for vr in vehicle_results:
                        vr_det = vr.get("detection", {})
                        if vr_det.get("track_id") == track_id:
                            make_model = vr.get("make_model", "unknown")
                            lpr_results = vr.get("lpr", [])
                            if lpr_results and len(lpr_results) > 0:
                                license_plate = lpr_results[0].get("text")
                            break

                # Determine location
                over_driveway = is_over_driveway(bbox)
                location = "driveway" if over_driveway else "street"

                # Add initial detection to history with CURRENT state (not hardcoded MOVING)
                if self.detection_callback:
                    self.detection_callback(
                        vehicle_type="Vehicle",
                        make_model=make_model or "Unknown",
                        license_plate=license_plate or "No plate detected",
                        location=location,
                        status=state,  # Use current state, not hardcoded
                        frame=frame,
                        track_id=track_id,
                        session_id=self.session_id,
                        bbox=bbox,
                        vehicle_results=vehicle_results
                    )

                self.tracked_vehicles.add(session_track_id)
                logger.info(f"[Parking] 👀 New vehicle #{track_id} detected ({location}) in state {state} [session: {self.session_id}]")

            # Update track state
            track.state = state

            if state == 'PARKED':
                currently_parked.append({
                    'track_id': track_id,
                    'duration': track.time_stationary(),
                    'bbox': bbox,
                    'confidence': parking_status['confidence'],
                    'state': state
                })

                # Check if this is newly parked (transition to PARKED)
                if prev_state != 'PARKED':
                    track.parking_start_time = time.time()
                    event = {
                        'track_id': track_id,
                        'timestamp': track.parking_start_time,
                        'bbox': bbox,
                        'scene_description': scene_description
                    }
                    newly_parked.append(event)
                    self.parking_events.append(event)

                    # Extract vehicle data for all parked vehicles
                    make_model = None
                    license_plate = None
                    if vehicle_results:
                        for vr in vehicle_results:
                            vr_det = vr.get("detection", {})
                            if vr_det.get("track_id") == track_id:
                                make_model = vr.get("make_model", "unknown")
                                lpr_results = vr.get("lpr", [])
                                if lpr_results and len(lpr_results) > 0:
                                    license_plate = lpr_results[0].get("text")
                                break

                    # Check if vehicle is over driveway
                    over_driveway = is_over_driveway(bbox)
                    location = "driveway" if over_driveway else "street"

                    logger.info(f"[Parking] 🚗 Vehicle #{track_id} PARKED ({location})")

                    # Track ALL parked vehicles in web UI history
                    if self.detection_callback:
                        self.detection_callback(
                            vehicle_type="Vehicle",
                            make_model=make_model or "Unknown",
                            license_plate=license_plate or "No plate detected",
                            location=location,
                            status="PARKED",
                            frame=frame,  # Pass the frame for thumbnail
                            track_id=track_id,
                            session_id=self.session_id,
                            bbox=bbox,
                            vehicle_results=vehicle_results
                        )

                    # Only send notifications/reports for driveway violations
                    if over_driveway:
                        # Send email notification
                        if self.email_notifier:
                            logger.info(f"[Parking] 🚨 Vehicle #{track_id} is PARKED over driveway - sending email")
                            self.email_notifier.send_notification(
                                track_id=track_id,
                                state='PARKED',
                                bbox=bbox,
                                frame=frame,
                                scene_description=scene_description
                            )

                        # Submit SF311 report
                        if self.sf311_submitter:
                            logger.info(f"[Parking] 📋 Vehicle #{track_id} is PARKED over driveway - submitting SF311 report")
                            self.sf311_submitter.submit_report(
                                track_id=track_id,
                                bbox=bbox,
                                frame=frame,
                                make_model=make_model,
                                license_plate=license_plate,
                                scene_description=scene_description
                            )
            elif state == 'PARKING':
                # Vehicle is in the process of parking
                if prev_state == 'MOVING':
                    over_driveway = is_over_driveway(bbox)
                    location = "driveway" if over_driveway else "street"
                    logger.info(f"[Parking] 🚙 Vehicle #{track_id} is PARKING (slowing down) at {location}")

                    # Extract vehicle data for parking vehicles
                    make_model = None
                    license_plate = None
                    if vehicle_results:
                        for vr in vehicle_results:
                            vr_det = vr.get("detection", {})
                            if vr_det.get("track_id") == track_id:
                                make_model = vr.get("make_model", "unknown")
                                lpr_results = vr.get("lpr", [])
                                if lpr_results and len(lpr_results) > 0:
                                    license_plate = lpr_results[0].get("text")
                                break

                    # Update detection status to PARKING
                    if self.detection_callback:
                        self.detection_callback(
                            vehicle_type="Vehicle",
                            make_model=make_model or "Unknown",
                            license_plate=license_plate or "No plate detected",
                            location=location,
                            status="PARKING",
                            frame=frame,
                            track_id=track_id,
                            session_id=self.session_id,
                            bbox=bbox,
                            vehicle_results=vehicle_results
                        )

                    # Send notification for vehicles slowing down over driveway
                    if over_driveway and self.email_notifier:
                        logger.warning(f"[Parking] ⚠️  Vehicle #{track_id} is PARKING over driveway - sending notification")
                        self.email_notifier.send_notification(
                            track_id=track_id,
                            state='PARKING',
                            bbox=bbox,
                            frame=frame,
                            scene_description=f"Vehicle is slowing down/parking over driveway"
                        )

                currently_parked.append({
                    'track_id': track_id,
                    'duration': 0.0,
                    'bbox': bbox,
                    'confidence': parking_status['confidence'],
                    'state': state
                })
            else:  # MOVING
                # Vehicle is moving - check if it departed
                if prev_state == 'PARKED':
                    duration = track.time_stationary()
                    logger.info(f"[Parking] 🚙 Vehicle #{track_id} departed after {duration:.1f}s")
                track.parking_start_time = None

        # Clean up tracks that are no longer visible
        self._cleanup_old_tracks(current_track_ids)

        return {
            'newly_parked': newly_parked,
            'currently_parked': currently_parked,
            'total_parked': len(currently_parked),
            'scene_mentions_parking': self._scene_mentions_parking(scene_description)
        }

    def _check_parking_status(
        self,
        track: VehicleTrackState,
        gemma_classification: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Check vehicle state based on motion heuristics and Gemma classification.

        Args:
            track: Vehicle track state
            gemma_classification: 'PARKED', 'PARKING', or 'MOVING' from Gemma, or None

        Returns:
            Dict with state ('MOVING', 'PARKING', 'PARKED') and confidence score
        """
        # Need minimum tracking duration
        if track.time_tracked() < self.min_tracking_duration:
            return {'state': 'MOVING', 'is_parked': False, 'confidence': 0.0}

        # Need enough position history
        if len(track.positions) < 5:
            return {'state': 'MOVING', 'is_parked': False, 'confidence': 0.0}

        # Calculate motion metrics
        motion_var = track.get_motion_variance(window=10)
        avg_speed = track.get_average_speed(window=10)
        speed_trend = track.get_speed_trend(window=10)

        # Apply hysteresis: use stricter thresholds for unparking
        if track.state == 'PARKED':
            effective_motion_threshold = self.motion_threshold * self.hysteresis_factor
            effective_speed_threshold = self.speed_threshold * self.hysteresis_factor
        else:
            effective_motion_threshold = self.motion_threshold
            effective_speed_threshold = self.speed_threshold

        # Determine motion-based state
        is_stationary = (
            motion_var < effective_motion_threshold and
            avg_speed < effective_speed_threshold
        )

        # Detect parking transition: decelerating with moderate speed
        # Using absolute thresholds to avoid false positives from bbox jitter
        is_parking_motion = (
            not is_stationary and  # Not yet stopped
            avg_speed > 100.0 and  # Clearly moving (pixels/second)
            avg_speed < 200.0 and  # But not too fast
            motion_var > 200.0 and  # Significant position variance (pixels^2)
            speed_trend < -5.0  # Strong deceleration (pixels/s^2)
        )

        # Combine with Gemma classification
        motion_state = 'PARKED' if is_stationary else ('PARKING' if is_parking_motion else 'MOVING')

        # Add raw Gemma classification to history and get smoothed version
        if gemma_classification:
            track.add_gemma_classification(gemma_classification)

        # Use smoothed Gemma classification for hysteresis
        smoothed_gemma = track.get_smoothed_gemma_classification()

        if smoothed_gemma:
            # Gemma has classification - combine intelligently using smoothed classification
            if smoothed_gemma == 'PARKED' and motion_state == 'PARKED':
                state = 'PARKED'  # Both agree
                confidence_boost = 0.3
            elif smoothed_gemma == 'PARKING' or motion_state == 'PARKING':
                state = 'PARKING'  # Either detects parking
                confidence_boost = 0.2
            elif smoothed_gemma == 'PARKED' and motion_state != 'MOVING':
                state = 'PARKED' if self.gemma_weight > 0.5 else motion_state
                confidence_boost = 0.1
            elif smoothed_gemma == 'MOVING' and motion_state == 'PARKED':
                state = 'MOVING'  # Gemma overrides if it says moving
                confidence_boost = 0.0
            else:
                state = smoothed_gemma if self.gemma_weight > 0.5 else motion_state
                confidence_boost = 0.1
        else:
            # No Gemma - use motion only
            state = motion_state
            confidence_boost = 0.0

        # Handle parking duration for PARKED state
        if state == 'PARKED':
            if track.parking_start_time is None:
                track.parking_start_time = time.time()
                stationary_time = 0.0
            else:
                stationary_time = track.time_stationary()

            # Only confirm as PARKED if been stationary long enough
            # BUT: if vehicle was already confirmed PARKED, don't downgrade it
            if stationary_time < self.stationary_duration and track.state != 'PARKED':
                state = 'PARKING'  # Still in transition (first time parking)
        else:
            # Reset parking timer if not parked
            if track.parking_start_time is not None:
                track.parking_start_time = None
            stationary_time = 0.0

        # Calculate confidence
        motion_confidence = 1.0 - min(motion_var / self.motion_threshold, 1.0)
        speed_confidence = 1.0 - min(avg_speed / self.speed_threshold, 1.0)

        if state == 'PARKED':
            duration_confidence = min(stationary_time / self.stationary_duration, 1.0)
            base_confidence = (motion_confidence + speed_confidence + duration_confidence) / 3
        elif state == 'PARKING':
            # For parking state, consider deceleration
            decel_confidence = min(abs(speed_trend) / 5.0, 1.0) if speed_trend < 0 else 0.0
            base_confidence = (speed_confidence + decel_confidence) / 2
        else:  # MOVING
            base_confidence = 1.0 - speed_confidence  # High speed = high moving confidence

        final_confidence = min(base_confidence + confidence_boost, 1.0)

        return {
            'state': state,
            'is_parked': (state == 'PARKED'),
            'confidence': final_confidence,
            'motion_variance': motion_var,
            'avg_speed': avg_speed,
            'speed_trend': speed_trend,
            'stationary_duration': stationary_time,
            'gemma_classification': gemma_classification
        }

    def _scene_mentions_parking(self, scene_description: Optional[str]) -> bool:
        """Check if scene description mentions parking-related keywords."""
        if not scene_description:
            return False

        scene_lower = scene_description.lower()
        return any(keyword in scene_lower for keyword in self.parking_keywords)

    def _cleanup_old_tracks(self, current_track_ids: set, timeout: float = 10.0):
        """Remove tracks that haven't been seen recently."""
        now = time.time()
        to_remove = []

        for track_id, track in self.tracks.items():
            if track_id not in current_track_ids:
                if now - track.last_seen > timeout:
                    to_remove.append(track_id)
                    if track.state == 'PARKED':
                        duration = track.time_stationary()
                        logger.info(f"[Parking] Vehicle #{track_id} left (was parked {duration:.1f}s)")

        for track_id in to_remove:
            del self.tracks[track_id]
            # Also remove from tracked_vehicles to allow re-tracking if vehicle returns
            session_track_id = f"{self.session_id}_{track_id}"
            if session_track_id in self.tracked_vehicles:
                self.tracked_vehicles.remove(session_track_id)

    def get_stats(self) -> Dict[str, Any]:
        """Get parking detector statistics."""
        return {
            'active_tracks': len(self.tracks),
            'parked_vehicles': sum(1 for t in self.tracks.values() if t.is_parked),
            'total_parking_events': len(self.parking_events),
            'recent_events': self.parking_events[-10:]  # Last 10 events
        }

    def reset(self):
        """Reset all tracking state."""
        self.tracks.clear()
        self.parking_events.clear()
