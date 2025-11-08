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
        self.BBOX_COLOR = (0, 255, 0)      # Green for vehicles
        self.PLATE_COLOR = (0, 255, 255)   # Yellow for plates
        self.TEXT_BG_COLOR = (0, 0, 0)     # Black background for text
        self.TEXT_COLOR = (255, 255, 255)  # White text

        # Styling
        self.BBOX_THICKNESS = 2
        self.PLATE_THICKNESS = 2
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
                       driveway_poly: Any = None) -> np.ndarray:
        """
        Annotate a frame with all detection information.

        Args:
            frame: BGR numpy array
            detections: List of YOLO detections with bbox, cls_name, confidence
            vehicle_results: List of dicts with make_model, lpr results
            scene_description: Optional scene description text
            driveway_poly: Optional Shapely polygon for driveway zone

        Returns:
            Annotated frame (BGR numpy array)
        """
        annotated = frame.copy()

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

            x1, y1, x2, y2 = map(int, bbox)

            # Draw bounding box
            cv2.rectangle(annotated, (x1, y1), (x2, y2),
                         self.BBOX_COLOR, self.BBOX_THICKNESS)

            # Draw class label with confidence
            label = f"{cls_name} {confidence:.2f}"
            self.draw_text_with_background(annotated, label, (x1, y1 - 5))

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

        return annotated
