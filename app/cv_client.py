#!/usr/bin/env python3
"""
CV Client - API Communication Module

Manages WebSocket connection to API backend for real-time approval workflow.
Submits detections and listens for user approvals.
"""
import asyncio
import base64
import json
import logging
import threading
from typing import Callable, Optional

import cv2
import numpy as np
import requests
import websockets

logger = logging.getLogger(__name__)


class APIClient:
    """
    Client for communicating with API backend.

    Handles:
    - Submitting detections via REST
    - WebSocket connection for receiving approvals
    - Auto-reconnection on disconnect
    - Callback for approval events
    """

    def __init__(self, api_url: str):
        """
        Initialize API client.

        Args:
            api_url: Base URL of API backend (e.g., http://localhost:5000)
        """
        self.api_url = api_url.rstrip('/')
        self.ws_url = api_url.replace('http://', 'ws://').replace('https://', 'wss://').rstrip('/')

        self.ws_connection: Optional[websockets.WebSocketClientProtocol] = None
        self.ws_running = False
        self.ws_task: Optional[asyncio.Task] = None

        # Callback for when approval is received
        self.on_approval_callback: Optional[Callable] = None

        # Event loop for WebSocket (runs in background thread)
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.ws_thread: Optional[threading.Thread] = None

        logger.info(f"API Client initialized: {api_url}")

    def submit_detection(
        self,
        frame: np.ndarray,
        vehicle_make_model: Optional[str] = None,
        license_plate: Optional[str] = None,
        scene_description: Optional[str] = None,
        bounding_box: Optional[dict] = None,
        timestamp: Optional[str] = None,
        raw_frame: Optional[np.ndarray] = None
    ) -> Optional[str]:
        """
        Submit a detection to the API backend.

        Args:
            frame: Annotated frame (BGR image) - shown in approval UI
            vehicle_make_model: Vehicle description
            license_plate: License plate text
            scene_description: Scene description
            bounding_box: Bounding box coordinates
            timestamp: ISO timestamp
            raw_frame: Raw frame without annotations - used for SF311 filing

        Returns:
            detection_id if successful, None otherwise
        """
        try:
            # Encode annotated frame as base64 JPEG (for approval UI)
            ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ret:
                logger.error("Failed to encode annotated frame")
                return None

            image_base64 = base64.b64encode(buffer).decode('utf-8')

            # Encode raw frame if provided (for SF311 filing)
            raw_image_base64 = None
            if raw_frame is not None:
                ret, raw_buffer = cv2.imencode('.jpg', raw_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if ret:
                    raw_image_base64 = base64.b64encode(raw_buffer).decode('utf-8')
                else:
                    logger.warning("Failed to encode raw frame, using annotated frame for SF311")

            # Prepare payload
            payload = {
                "vehicle_make_model": vehicle_make_model,
                "license_plate": license_plate,
                "scene_description": scene_description,
                "image_base64": image_base64,  # Annotated frame for UI
                "raw_image_base64": raw_image_base64,  # Raw frame for SF311
                "bounding_box": bounding_box,
                "timestamp": timestamp
            }

            # POST to API
            response = requests.post(
                f"{self.api_url}/api/detections",
                json=payload,
                timeout=10
            )

            response.raise_for_status()
            data = response.json()

            detection_id = data.get("detection_id")
            logger.info(f"Detection submitted: {detection_id} - {vehicle_make_model}")

            return detection_id

        except requests.RequestException as e:
            logger.error(f"Failed to submit detection: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error submitting detection: {e}")
            return None

    def set_approval_callback(self, callback: Callable):
        """
        Set callback function to be called when approval is received.

        Callback signature: async def callback(approval_data: dict)

        approval_data format:
        {
            "type": "approval",
            "detection_id": "uuid",
            "action_type": "file_311",
            "detection": { ... }
        }
        """
        self.on_approval_callback = callback
        logger.info("Approval callback registered")

    def start_websocket(self):
        """Start WebSocket connection in background thread."""
        if self.ws_running:
            logger.warning("WebSocket already running")
            return

        self.ws_running = True

        # Create event loop in separate thread
        self.ws_thread = threading.Thread(
            target=self._run_websocket_loop,
            daemon=True,
            name="APIClient-WebSocket"
        )
        self.ws_thread.start()

        logger.info("WebSocket thread started")

    def stop_websocket(self):
        """Stop WebSocket connection."""
        self.ws_running = False

        if self.loop and self.ws_task:
            # Cancel task
            self.loop.call_soon_threadsafe(self.ws_task.cancel)

        if self.ws_thread:
            self.ws_thread.join(timeout=5)

        logger.info("WebSocket stopped")

    def _run_websocket_loop(self):
        """Run event loop in thread (internal)."""
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

        try:
            self.loop.run_until_complete(self._websocket_handler())
        except Exception as e:
            logger.error(f"WebSocket loop error: {e}")
        finally:
            self.loop.close()

    async def _websocket_handler(self):
        """Handle WebSocket connection with auto-reconnect (internal)."""
        reconnect_delay = 1  # Start with 1 second
        max_delay = 60  # Max 60 seconds

        while self.ws_running:
            try:
                logger.info(f"Connecting to WebSocket: {self.ws_url}/ws/actions")

                async with websockets.connect(
                    f"{self.ws_url}/ws/actions",
                    ping_interval=30,
                    ping_timeout=10
                ) as websocket:
                    self.ws_connection = websocket
                    logger.info("WebSocket connected to API backend")

                    # Reset reconnect delay on successful connection
                    reconnect_delay = 1

                    # Listen for messages
                    async for message in websocket:
                        try:
                            data = json.loads(message)

                            if data.get("type") == "approval":
                                logger.info(f"Approval received: {data.get('detection_id')}")

                                # Call callback if registered
                                if self.on_approval_callback:
                                    if asyncio.iscoroutinefunction(self.on_approval_callback):
                                        await self.on_approval_callback(data)
                                    else:
                                        # Run sync callback in executor
                                        await asyncio.get_event_loop().run_in_executor(
                                            None, self.on_approval_callback, data
                                        )

                        except json.JSONDecodeError:
                            logger.warning(f"Invalid JSON received: {message}")
                        except Exception as e:
                            logger.error(f"Error processing message: {e}")

            except websockets.exceptions.WebSocketException as e:
                logger.warning(f"WebSocket connection failed: {e}")
            except Exception as e:
                logger.error(f"WebSocket error: {e}")
            finally:
                self.ws_connection = None

            if not self.ws_running:
                break

            # Exponential backoff
            logger.info(f"Reconnecting in {reconnect_delay} seconds...")
            await asyncio.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, max_delay)

        logger.info("WebSocket handler exited")

    def report_action_complete(self, detection_id: str, result: Optional[dict] = None):
        """
        Report successful action completion to API backend.

        Args:
            detection_id: Detection ID
            result: Optional result data (e.g., confirmation number)
        """
        try:
            payload = {
                "detection_id": detection_id,
                "status": "completed",
                "result": result or {}
            }

            response = requests.post(
                f"{self.api_url}/api/actions/{detection_id}/complete",
                json=payload,
                timeout=10
            )

            response.raise_for_status()
            logger.info(f"Action completion reported for {detection_id}")

        except requests.RequestException as e:
            logger.error(f"Failed to report action completion: {e}")
        except Exception as e:
            logger.error(f"Unexpected error reporting completion: {e}")

    def report_action_failed(self, detection_id: str, error: str):
        """
        Report failed action to API backend.

        Args:
            detection_id: Detection ID
            error: Error message
        """
        try:
            payload = {
                "detection_id": detection_id,
                "status": "failed",
                "result": {"error": error}
            }

            response = requests.post(
                f"{self.api_url}/api/actions/{detection_id}/failed",
                json=payload,
                timeout=10
            )

            response.raise_for_status()
            logger.error(f"Action failure reported for {detection_id}: {error}")

        except requests.RequestException as e:
            logger.error(f"Failed to report action failure: {e}")
        except Exception as e:
            logger.error(f"Unexpected error reporting failure: {e}")

    def is_connected(self) -> bool:
        """Check if WebSocket is connected."""
        return self.ws_connection is not None and self.ws_connection.open
