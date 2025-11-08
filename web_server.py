#!/usr/bin/env python3
"""
Flask web server for driveway-vision real-time video streaming.

Serves annotated video frames with detection results via MJPEG stream.
"""
from flask import Flask, Response, render_template, jsonify
import cv2
import threading
import queue
import time
from typing import Optional
import numpy as np

app = Flask(__name__)

# Global frame queue - populated by gstreamer pipeline
# Thread-safe queue for passing annotated frames from processing to web server
annotated_frame_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=2)

# Stats tracking
stats = {
    "fps": 0,
    "frames_served": 0,
    "detections": 0,
    "last_update": time.time()
}
stats_lock = threading.Lock()


def generate_frames():
    """
    Generator function that yields MJPEG frames for streaming.
    Reads from the global annotated_frame_queue.
    """
    frame_count = 0
    start_time = time.time()

    while True:
        try:
            # Get annotated frame from queue (with timeout to avoid hanging)
            frame = annotated_frame_queue.get(timeout=1.0)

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
                frame_count = 0
                start_time = time.time()

        except queue.Empty:
            # No frame available - yield a blank frame or continue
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
    """Return current streaming statistics as JSON."""
    with stats_lock:
        return jsonify(stats)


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
