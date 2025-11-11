#!/usr/bin/env python3
"""
Flask web server for driveway-vision real-time video streaming.

Serves annotated video frames with detection results via MJPEG stream.
Provides REST API endpoints for PWA and future native iOS app integration.
"""
from flask import Flask, Response, render_template, jsonify, request, send_from_directory
from flask_cors import CORS
import cv2
import threading
import queue
import time
from typing import Optional, List, Dict, Any
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path

app = Flask(__name__, static_folder='static', static_url_path='/static')

# Enable CORS for specific origins only (security)
# Allows PWA to access CV backend from localhost, local network, and Cloudflare tunnels
CORS(app, resources={
    r"/*": {
        "origins": [
            "http://localhost:5000",
            "http://localhost:5000",  # Your laptop IP
            "https://informational-varied-coat-flowers.trycloudflare.com",  # Cloudflare tunnel
        ],
        "methods": ["GET", "POST", "OPTIONS"],
        "allow_headers": ["Content-Type"],
        "supports_credentials": True
    }
})

# Global frame queue - populated by gstreamer pipeline
# Thread-safe queue for passing annotated frames from processing to web server
annotated_frame_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=2)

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


@app.route('/')
def index():
    """Render the main web interface."""
    return render_template('index.html')


@app.route('/video_feed')
def video_feed():
    """Video streaming route. Returns MJPEG stream."""
    return Response(
        generate_frames(),
        mimetype='multipart/x-mixed-replace; boundary=frame'
    )


@app.route('/stats')
def get_stats():
    """Return current streaming statistics as JSON (legacy endpoint)."""
    with stats_lock:
        return jsonify(stats)


# ============================================
# REST API Endpoints (for PWA and iOS app)
# ============================================

@app.route('/api/status')
def api_status():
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

        return jsonify({
            "pipeline_running": stats["pipeline_running"],
            "fps": round(stats["fps"], 2),
            "uptime_seconds": int(uptime),
            "last_detection": last_detection_time,
            "total_detections": len(detection_history)
        })


@app.route('/api/detections')
def api_detections():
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
    limit = int(request.args.get('limit', 20))
    hours = int(request.args.get('hours', 24))

    cutoff_time = datetime.now() - timedelta(hours=hours)

    with detection_history_lock:
        # Filter by time window
        recent_detections = [
            d for d in detection_history
            if datetime.fromisoformat(d["timestamp"]) > cutoff_time
        ]

        # Limit results
        limited_detections = recent_detections[-limit:]

        return jsonify({
            "detections": limited_detections,
            "total": len(recent_detections),
            "limit": limit
        })


@app.route('/api/latest-frame')
def api_latest_frame():
    """
    GET /api/latest-frame
    Returns the latest annotated frame as JPEG.

    Used for notifications and single-frame requests.
    """
    with latest_frame_lock:
        if latest_frame is None:
            return jsonify({"error": "No frame available"}), 404

        # Encode frame as JPEG
        ret, buffer = cv2.imencode('.jpg', latest_frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ret:
            return jsonify({"error": "Failed to encode frame"}), 500

        return Response(
            buffer.tobytes(),
            mimetype='image/jpeg',
            headers={
                'Cache-Control': 'no-cache, no-store, must-revalidate',
                'Pragma': 'no-cache',
                'Expires': '0'
            }
        )


@app.route('/api/settings', methods=['GET', 'POST'])
def api_settings():
    """
    GET /api/settings - Get current settings
    POST /api/settings - Update settings

    Settings:
    {
        "notifications_enabled": bool,
        "sf311_enabled": bool,
        "email_enabled": bool,
        "polygon_points": [[x, y], ...]
    }
    """
    if request.method == 'GET':
        with settings_lock:
            return jsonify(settings)

    elif request.method == 'POST':
        data = request.get_json()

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

            return jsonify({
                "success": True,
                "settings": settings
            })


@app.route('/api/stream')
def api_stream():
    """
    GET /api/stream
    Alias for /video_feed for API consistency.
    """
    return video_feed()


# ============================================
# Helper Functions for Detection Tracking
# ============================================

def add_detection(vehicle_type: str, make_model: str, license_plate: str,
                 location: str = "driveway", status: str = "detected"):
    """
    Add a detection event to the history.
    Called by the pipeline when vehicles are detected.
    """
    with detection_history_lock:
        detection = {
            "id": len(detection_history) + 1,
            "timestamp": datetime.now().isoformat(),
            "vehicle_type": vehicle_type,
            "make_model": make_model,
            "license_plate": license_plate,
            "location": location,
            "status": status
        }

        detection_history.append(detection)

        # Keep only last MAX_DETECTION_HISTORY items
        if len(detection_history) > MAX_DETECTION_HISTORY:
            detection_history.pop(0)

        # Update stats
        with stats_lock:
            stats["detections"] = len(detection_history)

    print(f"[WebServer] Detection added: {vehicle_type} {make_model} ({license_plate})")


# Export for use by pipeline
__all__ = ['app', 'annotated_frame_queue', 'add_detection', 'run_server']


def run_server(host='0.0.0.0', port=5000, debug=False):
    """
    Run the Flask web server.

    Args:
        host: Host address to bind to (default: 0.0.0.0 for all interfaces)
        port: Port number (default: 5000)
        debug: Enable Flask debug mode
    """
    print(f"[WebServer] Starting web server on http://{host}:{port}")
    print(f"[WebServer] Access the web UI at http://localhost:{port}")
    app.run(host=host, port=port, debug=debug, threaded=True)


if __name__ == "__main__":
    # Standalone mode - for testing without the pipeline
    print("[WebServer] Running in standalone test mode")
    print("[WebServer] NOTE: No frames will appear without the pipeline running")
    run_server(debug=True)
