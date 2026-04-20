"""
Email notification system for parking events.
"""
import smtplib
import logging
import os
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from typing import Optional
import time
from datetime import datetime
import cv2

logger = logging.getLogger(__name__)


class EmailNotifier:
    """Sends email notifications for parking events."""

    def __init__(
        self,
        smtp_server: str = None,
        smtp_port: int = 587,
        sender_email: str = None,
        sender_password: str = None,
        recipient_email: str = None,
        cooldown_seconds: float = 300.0  # 5 minutes between emails for same vehicle
    ):
        """
        Initialize email notifier.

        Args:
            smtp_server: SMTP server address (e.g., 'smtp.gmail.com')
            smtp_port: SMTP port (587 for TLS, 465 for SSL)
            sender_email: Email address to send from
            sender_password: App password for sender email
            recipient_email: Email address to send notifications to
            cooldown_seconds: Minimum time between emails for the same vehicle
        """
        # Load from environment if not provided
        self.smtp_server = smtp_server or os.getenv('SMTP_SERVER', 'smtp.gmail.com')
        self.smtp_port = smtp_port or int(os.getenv('SMTP_PORT', '587'))
        self.sender_email = sender_email or os.getenv('SENDER_EMAIL')
        self.sender_password = sender_password or os.getenv('SENDER_PASSWORD')
        self.recipient_email = recipient_email or os.getenv('RECIPIENT_EMAIL')
        self.cooldown_seconds = cooldown_seconds

        # Track last notification time per track_id
        self.last_notification: dict[int, float] = {}

        # Validate configuration
        email_enabled = os.getenv('EMAIL_ENABLED', 'true').lower() == 'true'

        if not email_enabled:
            logger.info("[EmailNotifier] Email notifications DISABLED via EMAIL_ENABLED=false")
            self.enabled = False
        elif not all([self.sender_email, self.sender_password, self.recipient_email]):
            logger.warning("[EmailNotifier] WARNING: Email credentials not configured. Set SENDER_EMAIL, SENDER_PASSWORD, RECIPIENT_EMAIL environment variables.")
            self.enabled = False
        else:
            self.enabled = True
            logger.info(f"[EmailNotifier] Initialized. Will send to {self.recipient_email}")

    def should_notify(self, track_id: int) -> bool:
        """
        Check if enough time has passed since last notification for this vehicle.

        Args:
            track_id: Vehicle track ID

        Returns:
            True if notification should be sent
        """
        if not self.enabled:
            return False

        now = time.time()
        last_time = self.last_notification.get(track_id, 0)

        if now - last_time >= self.cooldown_seconds:
            return True

        return False

    def send_notification(
        self,
        track_id: int,
        state: str,
        bbox: tuple,
        frame: Optional[any] = None,
        scene_description: Optional[str] = None
    ) -> bool:
        """
        Send email notification about parking event.

        Args:
            track_id: Vehicle track ID
            state: Vehicle state ('PARKING' or 'PARKED')
            bbox: Bounding box [x1, y1, x2, y2]
            frame: Optional frame image (numpy array) to attach
            scene_description: Optional scene description

        Returns:
            True if email sent successfully
        """
        if not self.should_notify(track_id):
            return False

        try:
            # Create message
            msg = MIMEMultipart('related')
            msg['From'] = self.sender_email
            msg['To'] = self.recipient_email
            msg['Subject'] = f"🚗 Vehicle Detected in Driveway - {state}"

            # Create email body
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            x1, y1, x2, y2 = map(int, bbox)

            # Prepare image first if provided
            img_bytes = None
            if frame is not None:
                try:
                    # Draw bounding box on frame
                    frame_copy = frame.copy()
                    cv2.rectangle(frame_copy, (x1, y1), (x2, y2), (0, 0, 255), 3)
                    cv2.putText(frame_copy, f"Vehicle #{track_id} - {state}",
                               (x1, y1 - 10), cv2.FONT_HERSHEY_SIMPLEX,
                               0.9, (0, 0, 255), 2)

                    # Encode as JPEG
                    _, img_encoded = cv2.imencode('.jpg', frame_copy)
                    img_bytes = img_encoded.tobytes()
                except Exception as e:
                    logger.error(f"[EmailNotifier] Failed to process image: {e}")

            # Build HTML body with embedded image
            scene_html = ""
            if scene_description:
                scene_html = f"""
                <p><strong>Scene Description:</strong></p>
                <p style="background-color: #f5f5f5; padding: 10px; border-radius: 5px;">{scene_description}</p>
                """

            img_html = ""
            if img_bytes:
                img_html = f"""
                <p><strong>Frame Capture:</strong></p>
                <img src="cid:vehicle_image" style="max-width: 100%; border: 2px solid #ddd; border-radius: 5px;">
                """

            html_body = f"""
            <html>
              <body style="font-family: Arial, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px;">
                <h2 style="color: #d32f2f;">🚗 Vehicle Detected in Driveway</h2>

                <table style="width: 100%; border-collapse: collapse; margin: 20px 0;">
                  <tr style="background-color: #f5f5f5;">
                    <td style="padding: 10px; border: 1px solid #ddd;"><strong>Time:</strong></td>
                    <td style="padding: 10px; border: 1px solid #ddd;">{timestamp}</td>
                  </tr>
                  <tr>
                    <td style="padding: 10px; border: 1px solid #ddd;"><strong>Vehicle ID:</strong></td>
                    <td style="padding: 10px; border: 1px solid #ddd;">#{track_id}</td>
                  </tr>
                  <tr style="background-color: #f5f5f5;">
                    <td style="padding: 10px; border: 1px solid #ddd;"><strong>Status:</strong></td>
                    <td style="padding: 10px; border: 1px solid #ddd;"><span style="color: #d32f2f; font-weight: bold;">{state}</span></td>
                  </tr>
                  <tr>
                    <td style="padding: 10px; border: 1px solid #ddd;"><strong>Location:</strong></td>
                    <td style="padding: 10px; border: 1px solid #ddd;">[{x1}, {y1}, {x2}, {y2}]</td>
                  </tr>
                </table>

                {scene_html}
                {img_html}

                <hr style="margin-top: 30px; border: none; border-top: 1px solid #ddd;">
                <p style="color: #666; font-size: 12px;">Driveway Watcher Alert System</p>
              </body>
            </html>
            """

            msg.attach(MIMEText(html_body, 'html'))

            # Attach image with Content-ID for inline display
            if img_bytes:
                try:
                    image = MIMEImage(img_bytes, name=f'vehicle_{track_id}.jpg')
                    image.add_header('Content-ID', '<vehicle_image>')
                    image.add_header('Content-Disposition', 'inline', filename=f'vehicle_{track_id}.jpg')
                    msg.attach(image)
                except Exception as e:
                    logger.error(f"[EmailNotifier] Failed to attach image: {e}")

            # Send email
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.sender_email, self.sender_password)
                server.send_message(msg)

            # Update last notification time
            self.last_notification[track_id] = time.time()
            logger.info(f"[EmailNotifier] ✉️  Sent notification for vehicle #{track_id} ({state})")
            return True

        except Exception as e:
            logger.error(f"[EmailNotifier] Failed to send email: {e}")
            return False

    def cleanup_old_tracks(self, current_track_ids: set):
        """Remove notification history for tracks that no longer exist."""
        to_remove = [tid for tid in self.last_notification.keys() if tid not in current_track_ids]
        for tid in to_remove:
            del self.last_notification[tid]
