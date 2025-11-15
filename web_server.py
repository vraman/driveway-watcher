#!/usr/bin/env python3
"""
FastAPI web server for driveway-vision real-time video streaming.

Serves annotated video frames with detection results via MJPEG stream.
Provides REST API endpoints for PWA and future native iOS app integration.
"""
from fastapi import FastAPI, Response, Request
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import cv2
import threading
import queue
import time
from typing import Optional, List, Dict, Any
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
import uvicorn
import os

app = FastAPI(title="Driveway Vision CV Backend")

# Mount static file directories at root level for proper serving
app.mount("/css", StaticFiles(directory="static/css"), name="css")
app.mount("/js", StaticFiles(directory="static/js"), name="js")
app.mount("/icons", StaticFiles(directory="static/icons"), name="icons")
app.mount("/static", StaticFiles(directory="static"), name="static")

# Enable CORS for specific origins only (security)
# Allows PWA to access CV backend from localhost, local network, and Cloudflare tunnels
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5000",
        "http://localhost:5000",  # Your laptop IP
        "https://informational-varied-coat-flowers.trycloudflare.com",  # Old Cloudflare tunnel
        "https://universal-prozac-uniprotkb-passing.trycloudflare.com",  # Old API tunnel
        "https://distant-define-trains-arrivals.trycloudflare.com",  # Old API tunnel
        "https://sequences-plastic-food-best.trycloudflare.com",  # Current API tunnel
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Global frame queue - populated by gstreamer pipeline
# Thread-safe queue for passing annotated frames from processing to web server
annotated_frame_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=2)

# Create thumbnails directory
THUMBNAILS_DIR = Path("static/thumbnails")
THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)

# Stats tracking
stats = {
    "fps": 0,
    "frames_served": 0,
    "detections": 0,
    "last_update": time.time(),
    "pipeline_running": False,
    "start_time": datetime.now()
}
stats_lock = threading.Lock()

# Detection history (stores recent detections for API)
detection_history: List[Dict[str, Any]] = []
detection_history_lock = threading.Lock()
MAX_DETECTION_HISTORY = 100  # Keep last 100 detections

# Settings (for future API control)
settings = {
    "notifications_enabled": True,
    "sf311_enabled": False,
    "email_enabled": True,
    "polygon_points": []  # Driveway polygon coordinates
}
settings_lock = threading.Lock()

# Latest frame for single-frame API endpoint
latest_frame: Optional[np.ndarray] = None
latest_frame_lock = threading.Lock()


def generate_frames():
    """
    Generator function that yields MJPEG frames for streaming.
    Reads from the global annotated_frame_queue.
    """
    global latest_frame
    frame_count = 0
    start_time = time.time()

    while True:
        try:
            # Get annotated frame from queue (with timeout to avoid hanging)
            frame = annotated_frame_queue.get(timeout=1.0)

            # Store latest frame for API access
            with latest_frame_lock:
                latest_frame = frame.copy()

            # Encode frame as JPEG
            ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ret:
                continue

            frame_bytes = buffer.tobytes()

            # Yield frame in MJPEG format
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

            # Update stats
            frame_count += 1
            elapsed = time.time() - start_time

            if elapsed >= 1.0:  # Update FPS every second
                with stats_lock:
                    stats["fps"] = frame_count / elapsed
                    stats["frames_served"] += frame_count
                    stats["last_update"] = time.time()
                    stats["pipeline_running"] = True
                frame_count = 0
                start_time = time.time()

        except queue.Empty:
            # No frame available - yield a blank frame or continue
            with stats_lock:
                stats["pipeline_running"] = False
            continue
        except Exception as e:
            print(f"[WebServer] Error generating frame: {e}")
            continue


@app.get('/')
async def index():
    """Serve the main web interface."""
    return FileResponse('static/index.html')


@app.get('/video_feed')
async def video_feed():
    """Video streaming route. Returns MJPEG stream."""
    return StreamingResponse(
        generate_frames(),
        media_type='multipart/x-mixed-replace; boundary=frame'
    )


@app.get('/stats')
async def get_stats():
    """Return current streaming statistics as JSON (legacy endpoint)."""
    with stats_lock:
        return stats


# ============================================
# REST API Endpoints (for PWA and iOS app)
# ============================================

@app.get('/api/status')
async def api_status():
    """
    GET /api/status
    Returns pipeline status and basic info.

    Response:
    {
        "pipeline_running": bool,
        "fps": float,
        "uptime_seconds": int,
        "last_detection": str (ISO timestamp),
        "total_detections": int
    }
    """
    with stats_lock:
        uptime = (datetime.now() - stats["start_time"]).total_seconds()

        # Get last detection time from history
        last_detection_time = None
        with detection_history_lock:
            if detection_history:
                last_detection_time = detection_history[-1]["timestamp"]

        return {
            "pipeline_running": stats["pipeline_running"],
            "fps": round(stats["fps"], 2),
            "uptime_seconds": int(uptime),
            "last_detection": last_detection_time,
            "total_detections": len(detection_history)
        }


@app.get('/api/detections')
async def api_detections(limit: int = 20, hours: int = 24):
    """
    GET /api/detections?limit=10&hours=24
    Returns recent detection events.

    Query params:
    - limit: Max number of detections to return (default: 20)
    - hours: Time window in hours (default: 24)

    Response:
    {
        "detections": [
            {
                "id": int,
                "timestamp": str,
                "vehicle_type": str,
                "make_model": str,
                "license_plate": str,
                "location": str,
                "status": str
            }
        ],
        "total": int,
        "limit": int
    }
    """
    cutoff_time = datetime.now() - timedelta(hours=hours)

    with detection_history_lock:
        # Filter by time window
        recent_detections = [
            d for d in detection_history
            if datetime.fromisoformat(d["timestamp"]) > cutoff_time
        ]

        # Limit results
        limited_detections = recent_detections[-limit:]

        return {
            "detections": limited_detections,
            "total": len(recent_detections),
            "limit": limit
        }


@app.get('/api/latest-frame')
async def api_latest_frame():
    """
    GET /api/latest-frame
    Returns the latest annotated frame as JPEG.

    Used for notifications and single-frame requests.
    """
    with latest_frame_lock:
        if latest_frame is None:
            return JSONResponse({"error": "No frame available"}, status_code=404)

        # Encode frame as JPEG
        ret, buffer = cv2.imencode('.jpg', latest_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ret:
            return JSONResponse({"error": "Failed to encode frame"}, status_code=500)

        return Response(
            content=buffer.tobytes(),
            media_type='image/jpeg',
            headers={
                'Cache-Control': 'no-cache, no-store, must-revalidate',
                'Pragma': 'no-cache',
                'Expires': '0'
            }
        )


@app.get('/api/settings')
async def api_settings_get():
    """
    GET /api/settings - Get current settings

    Settings:
    {
        "notifications_enabled": bool,
        "sf311_enabled": bool,
        "email_enabled": bool,
        "polygon_points": [[x, y], ...]
    }
    """
    with settings_lock:
        return settings


@app.post('/api/settings')
async def api_settings_post(request: Request):
    """
    POST /api/settings - Update settings
    """
    data = await request.json()

    with settings_lock:
        # Update settings
        if "notifications_enabled" in data:
            settings["notifications_enabled"] = bool(data["notifications_enabled"])

        if "sf311_enabled" in data:
            settings["sf311_enabled"] = bool(data["sf311_enabled"])

        if "email_enabled" in data:
            settings["email_enabled"] = bool(data["email_enabled"])

        if "polygon_points" in data:
            settings["polygon_points"] = data["polygon_points"]

        return {
            "success": True,
            "settings": settings
        }


@app.get('/api/stream')
async def api_stream():
    """
    GET /api/stream
    Alias for /video_feed for API consistency.
    """
    return await video_feed()


# ============================================
# Helper Functions for Detection Tracking
# ============================================

def add_detection(vehicle_type: str, make_model: str, license_plate: str,
                 location: str = "driveway", status: str = "detected",
                 frame: Optional[np.ndarray] = None):
    """
    Add a detection event to the history.
    Called by the pipeline when vehicles are detected.

    Args:
        vehicle_type: Type of vehicle
        make_model: Make and model classification
        license_plate: License plate text
        location: Location of detection
        status: Detection status (PARKED, MOVING, etc.)
        frame: Optional frame image to save as thumbnail
    """
    with detection_history_lock:
        detection_id = len(detection_history) + 1
        thumbnail_filename = None

        # Save thumbnail if frame provided
        if frame is not None:
            try:
                thumbnail_filename = f"detection_{detection_id}_{int(time.time())}.jpg"
                thumbnail_path = THUMBNAILS_DIR / thumbnail_filename

                # Resize frame to reasonable thumbnail size (320x180)
                height, width = frame.shape[:2]
                target_width = 320
                target_height = int(height * (target_width / width))
                thumbnail = cv2.resize(frame, (target_width, target_height))

                # Save as JPEG
                cv2.imwrite(str(thumbnail_path), thumbnail, [cv2.IMWRITE_JPEG_QUALITY, 85])
                print(f"[WebServer] Saved thumbnail: {thumbnail_filename}")
            except Exception as e:
                print(f"[WebServer] Error saving thumbnail: {e}")
                thumbnail_filename = None

        detection = {
            "id": detection_id,
            "timestamp": datetime.now().isoformat(),
            "vehicle_type": vehicle_type,
            "make_model": make_model,
            "license_plate": license_plate,
            "location": location,
            "status": status,
            "thumbnail": thumbnail_filename
        }

        detection_history.append(detection)

        # Keep only last MAX_DETECTION_HISTORY items
        if len(detection_history) > MAX_DETECTION_HISTORY:
            old_detection = detection_history.pop(0)
            # Clean up old thumbnail
            if old_detection.get("thumbnail"):
                try:
                    old_thumb_path = THUMBNAILS_DIR / old_detection["thumbnail"]
                    if old_thumb_path.exists():
                        old_thumb_path.unlink()
                except Exception as e:
                    print(f"[WebServer] Error removing old thumbnail: {e}")

        # Update stats
        with stats_lock:
            stats["detections"] = len(detection_history)

    print(f"[WebServer] Detection added: {vehicle_type} {make_model} ({license_plate})")


# Export for use by pipeline
__all__ = ['app', 'annotated_frame_queue', 'add_detection', 'run_server']


def run_server(host='0.0.0.0', port=8000, debug=False):
    """
    Run the FastAPI web server using uvicorn.

    Args:
        host: Host address to bind to (default: 0.0.0.0 for all interfaces)
        port: Port number (default: 8000)
        debug: Enable debug mode (reloading, etc.)
    """
    print(f"[WebServer] Starting FastAPI server on http://{host}:{port}")
    print(f"[WebServer] Access the web UI at http://localhost:{port}")
    print(f"[WebServer] Access video feed at http://localhost:{port}/video_feed")

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info" if not debug else "debug",
        access_log=True
    )


if __name__ == "__main__":
    # Standalone mode - for testing without the pipeline
    print("[WebServer] Running in standalone test mode")
    print("[WebServer] NOTE: No frames will appear without the pipeline running")
    run_server(debug=True)
