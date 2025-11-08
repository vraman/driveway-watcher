"""
Frame annotation utilities for drawing detection results on video frames.
"""
import cv2
import numpy as np
from typing import List, Dict, Any, Optional


class FrameAnnotator:
    """Handles drawing bounding boxes and text overlays on frames."""

    def __init__(self):
        # Colors (BGR format for OpenCV)
        self.BBOX_COLOR = (0, 255, 0)      # Green for moving vehicles
        self.PARKING_COLOR = (0, 165, 255)  # Orange for parking vehicles
        self.PARKED_COLOR = (0, 0, 255)    # Red for parked vehicles
        self.PLATE_COLOR = (0, 255, 255)   # Yellow for plates
        self.TEXT_BG_COLOR = (0, 0, 0)     # Black background for text
        self.TEXT_COLOR = (255, 255, 255)  # White text

        # Styling
        self.BBOX_THICKNESS = 2
        self.PLATE_THICKNESS = 2
        self.PARKING_THICKNESS = 3         # Thicker for parking vehicles
        self.PARKED_THICKNESS = 3          # Thicker for parked vehicles
        self.FONT = cv2.FONT_HERSHEY_SIMPLEX
        self.FONT_SCALE = 0.6
        self.TEXT_THICKNESS = 2
        self.PADDING = 5

    def draw_text_with_background(self, frame: np.ndarray, text: str,
                                   position: tuple, font_scale: float = None,
                                   bg_color: tuple = None, text_color: tuple = None):
        """Draw text with a background rectangle for better visibility."""
        font_scale = font_scale or self.FONT_SCALE
        bg_color = bg_color or self.TEXT_BG_COLOR
        text_color = text_color or self.TEXT_COLOR

        # Get text size
        (text_width, text_height), baseline = cv2.getTextSize(
            text, self.FONT, font_scale, self.TEXT_THICKNESS
        )

        x, y = position

        # Draw background rectangle
        cv2.rectangle(
            frame,
            (x, y - text_height - self.PADDING),
            (x + text_width + 2 * self.PADDING, y + baseline + self.PADDING),
            bg_color,
            -1  # Filled
        )

        # Draw text
        cv2.putText(
            frame,
            text,
            (x + self.PADDING, y),
            self.FONT,
            font_scale,
            text_color,
            self.TEXT_THICKNESS,
            cv2.LINE_AA
        )

        return text_height + baseline + 2 * self.PADDING

    def annotate_frame(self,
                       frame: np.ndarray,
                       detections: List[Dict[str, Any]],
                       vehicle_results: List[Dict[str, Any]] = None,
                       scene_description: str = None,
                       driveway_poly: Any = None,
                       parking_status: Dict[str, Any] = None) -> np.ndarray:
        """
        Annotate a frame with all detection information.

        Args:
            frame: BGR numpy array
            detections: List of YOLO detections with bbox, cls_name, confidence, track_id
            vehicle_results: List of dicts with make_model, lpr results
            scene_description: Optional scene description text
            driveway_poly: Optional Shapely polygon for driveway zone
            parking_status: Optional parking detection status

        Returns:
            Annotated frame (BGR numpy array)
        """
        annotated = frame.copy()

        # Build dict of track_id -> state for easy lookup
        track_states = {}
        if parking_status and parking_status.get('currently_parked'):
            for p in parking_status['currently_parked']:
                track_states[p['track_id']] = p.get('state', 'PARKED')

        # Draw driveway polygon if provided
        if driveway_poly is not None:
            pts = np.array(driveway_poly.exterior.coords, np.int32)
            pts = pts.reshape((-1, 1, 2))
            cv2.polylines(annotated, [pts], isClosed=True,
                         color=(0, 255, 0), thickness=2)

        # Draw all detections
        for det in detections:
            bbox = det['bbox']
            cls_name = det['cls_name']
            confidence = det.get('confidence', 1.0)
            track_id = det.get('track_id')

            x1, y1, x2, y2 = map(int, bbox)

            # Get vehicle state (MOVING, PARKING, or PARKED)
            state = track_states.get(track_id, 'MOVING') if track_id is not None else 'MOVING'

            # Choose color and thickness based on state
            if state == 'PARKED':
                box_color = self.PARKED_COLOR
                box_thickness = self.PARKED_THICKNESS
                label_bg = self.PARKED_COLOR
                state_indicator = " 🅿️ PARKED"
            elif state == 'PARKING':
                box_color = self.PARKING_COLOR
                box_thickness = self.PARKING_THICKNESS
                label_bg = self.PARKING_COLOR
                state_indicator = " 🚗 PARKING"
            else:  # MOVING
                box_color = self.BBOX_COLOR
                box_thickness = self.BBOX_THICKNESS
                label_bg = None
                state_indicator = ""

            # Draw bounding box
            cv2.rectangle(annotated, (x1, y1), (x2, y2), box_color, box_thickness)

            # Draw class label with confidence and track ID
            if track_id is not None:
                label = f"{cls_name} #{track_id} {confidence:.2f}{state_indicator}"
            else:
                label = f"{cls_name} {confidence:.2f}"

            self.draw_text_with_background(annotated, label, (x1, y1 - 5), bg_color=label_bg)

        # Draw vehicle-specific results (make/model, plates)
        if vehicle_results:
            for result in vehicle_results:
                bbox = result['bbox']
                x1, y1, x2, y2 = bbox

                # Draw make/model label
                make_model = result.get('make_model', 'unknown')
                if make_model and make_model != 'unknown':
                    label_y = y1 - 30
                    self.draw_text_with_background(
                        annotated, make_model, (x1, label_y),
                        bg_color=(255, 0, 0)  # Blue background for make/model
                    )

                # Draw license plates
                lpr_results = result.get('lpr', [])
                for lpr in lpr_results:
                    plate_text = lpr.get('text', '')
                    plate_conf = lpr.get('confidence', 0.0)
                    plate_bbox = lpr.get('bbox', None)

                    if plate_bbox:
                        # Draw plate bounding box (relative to vehicle crop)
                        px1, py1, px2, py2 = plate_bbox
                        px1 += x1
                        py1 += y1
                        px2 += x1
                        py2 += y1

                        cv2.rectangle(annotated, (px1, py1), (px2, py2),
                                     self.PLATE_COLOR, self.PLATE_THICKNESS)

                        # Draw plate text
                        plate_label = f"{plate_text} ({plate_conf:.2f})"
                        self.draw_text_with_background(
                            annotated, plate_label, (px1, max(py1 - 5, 10)),
                            bg_color=(0, 255, 255)  # Yellow background for plates
                        )

        # Draw scene description at top
        if scene_description:
            # Wrap long descriptions to multiple lines
            max_width = frame.shape[1] - 20
            words = scene_description.split()
            lines = []
            current_line = []

            for word in words:
                test_line = ' '.join(current_line + [word])
                (text_width, _), _ = cv2.getTextSize(
                    test_line, self.FONT, 0.7, self.TEXT_THICKNESS
                )

                if text_width < max_width:
                    current_line.append(word)
                else:
                    if current_line:
                        lines.append(' '.join(current_line))
                    current_line = [word]

            if current_line:
                lines.append(' '.join(current_line))

            # Draw each line
            y_offset = 30
            for line in lines[:3]:  # Limit to 3 lines
                self.draw_text_with_background(
                    annotated, line, (10, y_offset),
                    font_scale=0.7,
                    bg_color=(50, 50, 50)  # Dark gray background
                )
                y_offset += 35

        # Draw parking status at bottom right
        if parking_status and parking_status.get('currently_parked'):
            # Count by state
            parked_count = sum(1 for p in parking_status['currently_parked'] if p.get('state') == 'PARKED')
            parking_count = sum(1 for p in parking_status['currently_parked'] if p.get('state') == 'PARKING')

            if parked_count > 0 or parking_count > 0:
                status_parts = []
                if parking_count > 0:
                    status_parts.append(f"🚗 {parking_count} PARKING")
                if parked_count > 0:
                    status_parts.append(f"🅿️  {parked_count} PARKED")

                parking_text = " | ".join(status_parts)

                # Get text size to position from right
                (text_width, text_height), baseline = cv2.getTextSize(
                    parking_text, self.FONT, 0.7, self.TEXT_THICKNESS
                )

                # Position at bottom right
                frame_height, frame_width = frame.shape[:2]
                x_pos = frame_width - text_width - 20
                y_pos = frame_height - 20

                # Use orange if any parking, red if only parked
                bg_color = self.PARKING_COLOR if parking_count > 0 else self.PARKED_COLOR

                self.draw_text_with_background(
                    annotated, parking_text, (x_pos, y_pos),
                    font_scale=0.7,
                    bg_color=bg_color,
                    text_color=self.TEXT_COLOR
                )

        return annotated
