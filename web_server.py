#!/usr/bin/env python3
"""
FastAPI Unified Backend for Driveway Watcher

Combines real-time video streaming and approval workflow management.
Serves annotated video frames via MJPEG stream and manages detection approvals.
Provides REST API endpoints and WebSocket connections for PWA and CV backend integration.
"""
from fastapi import FastAPI, Response, Request, WebSocket, WebSocketDisconnect, HTTPException, Header
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import cv2
import threading
import queue
import time
from typing import Optional, List, Dict, Any, Set
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
import uvicorn
import os
import secrets
import hmac
import json
import asyncio
import sqlite3
import uuid
import logging
import base64
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from app.frame_annotator import FrameAnnotator

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# ============================================
# Database Configuration
# ============================================

DB_PATH = Path("detections.db")

def init_db():
    """Initialize SQLite database with schema."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS detections (
            id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            vehicle_make_model TEXT,
            license_plate TEXT,
            scene_description TEXT,
            image_base64 TEXT,
            raw_image_base64 TEXT,
            bounding_box TEXT,

            -- Approval workflow
            requires_approval INTEGER DEFAULT 1,
            approval_status TEXT DEFAULT 'pending',
            approved_at TEXT,

            -- Action tracking
            action_type TEXT DEFAULT 'file_311',
            action_status TEXT,
            action_result TEXT,
            action_attempted_at TEXT,

            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_approval_status ON detections(approval_status)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_timestamp ON detections(timestamp DESC)")

    # Migration: Add raw_image_base64 column if it doesn't exist
    try:
        cursor.execute("SELECT raw_image_base64 FROM detections LIMIT 1")
    except sqlite3.OperationalError:
        # Column doesn't exist, add it
        logger.info("Adding raw_image_base64 column to existing database")
        cursor.execute("ALTER TABLE detections ADD COLUMN raw_image_base64 TEXT")
        conn.commit()
        logger.info("Migration complete: raw_image_base64 column added")

    conn.commit()
    conn.close()

    logger.info(f"Database initialized at {DB_PATH}")

# ============================================
# Authentication System
# ============================================

APP_PASSWORD = os.getenv("APP_PASSWORD", "")
if not APP_PASSWORD:
    raise RuntimeError("APP_PASSWORD environment variable must be set (see README for .env setup)")
TOKEN_EXPIRY_HOURS = 24
VALID_TOKENS: Dict[str, float] = {}  # token -> creation timestamp

def generate_token() -> str:
    """Generate a secure random token and record its creation time."""
    token = secrets.token_urlsafe(32)
    VALID_TOKENS[token] = time.time()
    return token

def verify_password(password: str) -> bool:
    """Verify password against configured password."""
    return hmac.compare_digest(password.encode("utf-8"), APP_PASSWORD.encode("utf-8"))

def is_valid_token(token: Optional[str]) -> bool:
    """Check if token is valid and not expired."""
    if token is None or token not in VALID_TOKENS:
        return False
    age_hours = (time.time() - VALID_TOKENS[token]) / 3600
    if age_hours > TOKEN_EXPIRY_HOURS:
        del VALID_TOKENS[token]
        return False
    return True

# ============================================
# WebSocket Connection Manager
# ============================================

class ConnectionManager:
    """Manages WebSocket connections for phones and CV backend."""

    def __init__(self):
        self.phone_connections: Set[WebSocket] = set()
        self.cv_backend: Optional[WebSocket] = None
        self._lock = asyncio.Lock()

    async def connect_phone(self, websocket: WebSocket):
        """Register a phone client connection."""
        await websocket.accept()
        async with self._lock:
            self.phone_connections.add(websocket)
        logger.info(f"Phone client connected. Total phones: {len(self.phone_connections)}")

    async def disconnect_phone(self, websocket: WebSocket):
        """Remove a phone client connection."""
        async with self._lock:
            self.phone_connections.discard(websocket)
        logger.info(f"Phone client disconnected. Total phones: {len(self.phone_connections)}")

    async def connect_cv_backend(self, websocket: WebSocket):
        """Register CV backend connection (only one allowed)."""
        await websocket.accept()
        async with self._lock:
            if self.cv_backend:
                logger.warning("CV backend already connected, replacing old connection")
            self.cv_backend = websocket
        logger.info("CV backend connected")

    async def disconnect_cv_backend(self):
        """Remove CV backend connection."""
        async with self._lock:
            self.cv_backend = None
        logger.info("CV backend disconnected")

    async def broadcast_to_phones(self, message: dict):
        """Send message to all connected phone clients."""
        disconnected = set()

        async with self._lock:
            for connection in self.phone_connections:
                try:
                    await connection.send_json(message)
                except Exception as e:
                    logger.error(f"Error sending to phone: {e}")
                    disconnected.add(connection)

            # Clean up disconnected clients
            self.phone_connections -= disconnected

        if disconnected:
            logger.info(f"Removed {len(disconnected)} disconnected phone clients")

    async def send_to_cv_backend(self, message: dict) -> bool:
        """Send message to CV backend. Returns True if successful."""
        async with self._lock:
            if not self.cv_backend:
                logger.warning("CV backend not connected, message not sent")
                return False

            try:
                await self.cv_backend.send_json(message)
                return True
            except Exception as e:
                logger.error(f"Error sending to CV backend: {e}")
                self.cv_backend = None
                return False


# Global connection manager
manager = ConnectionManager()

# ============================================
# Pydantic Models
# ============================================

class LoginRequest(BaseModel):
    password: str

class LoginResponse(BaseModel):
    success: bool
    token: str

class DetectionCreate(BaseModel):
    """Detection submission from CV backend."""
    vehicle_make_model: Optional[str] = None
    license_plate: Optional[str] = None
    scene_description: Optional[str] = None
    image_base64: Optional[str] = None
    raw_image_base64: Optional[str] = None  # Raw frame for SF311 filing
    bounding_box: Optional[dict] = None
    timestamp: Optional[str] = None

class ActionResult(BaseModel):
    """Action completion/failure from CV backend."""
    detection_id: str
    status: str  # "completed" or "failed"
    result: Optional[dict] = None

# ============================================
# FastAPI App with Lifespan
# ============================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup."""
    global main_event_loop
    main_event_loop = asyncio.get_running_loop()
    logger.info(f"Stored main event loop reference for WebSocket broadcasts")
    init_db()
    yield

app = FastAPI(title="Driveway Watcher - Unified Backend", lifespan=lifespan)

# ============================================
# Static File Mounts
# ============================================

# Mount static file directories at root level for proper serving
app.mount("/css", StaticFiles(directory="static/css"), name="css")
app.mount("/js", StaticFiles(directory="static/js"), name="js")
app.mount("/icons", StaticFiles(directory="static/icons"), name="icons")
app.mount("/static", StaticFiles(directory="static"), name="static")

# ============================================
# CORS Middleware
# ============================================

# Enable CORS (origins configurable via CORS_ORIGINS env var, comma-separated)
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:8000").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# ============================================
# Authentication Middleware
# ============================================

@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """Check authentication for all requests except login and static files."""
    path = request.url.path

    # Allow these paths without auth
    if (path == "/api/login" or
        path.startswith("/static/") or
        path.startswith("/icons/") or
        path.startswith("/css/") or
        path.startswith("/js/") or
        path.startswith("/manifest.json") or
        path.startswith("/favicon.ico") or
        path == "/sw.js" or
        path == "/"):
        return await call_next(request)

    # Allow internal API calls from localhost (CV backend to itself)
    client_host = request.client.host if request.client else None
    if client_host in ["127.0.0.1", "::1", "localhost"]:
        # Internal calls to /api/detections don't need auth
        if path == "/api/detections" and request.method == "POST":
            return await call_next(request)

    # Check for auth token in header OR query param (for img tags like video_feed)
    token = None

    # Try Authorization header first
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "")

    # For video feed and thumbnails, also check query param (img tags can't send headers)
    if not token and (path == "/video_feed" or path.startswith("/static/thumbnails/")):
        token = request.query_params.get("token")

    if not token:
        return JSONResponse(
            {"error": "Unauthorized", "message": "Please login"},
            status_code=401
        )

    logger.debug(f"Checking token: {token[:20]}... | Valid tokens count: {len(VALID_TOKENS)}")
    if not is_valid_token(token):
        logger.warning(f"Invalid token attempt: {token[:20]}...")
        return JSONResponse(
            {"error": "Unauthorized", "message": "Invalid or expired token"},
            status_code=401
        )

    # Token valid, continue
    return await call_next(request)

# ============================================
# Video Streaming Globals
# ============================================

# Global frame queue - populated by gstreamer pipeline
# Thread-safe queue for passing annotated frames from processing to web server
annotated_frame_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=2)

# Create thumbnails directory
THUMBNAILS_DIR = Path("static/thumbnails")
THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)

# Initialize frame annotator for thumbnail annotations
frame_annotator = FrameAnnotator()

# Store reference to event loop for WebSocket broadcasts from worker threads
main_event_loop = None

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

# Background thread to consume frames from queue and update latest_frame
def frame_consumer_worker():
    """Consume frames from annotated_frame_queue and update latest_frame for broadcast."""
    global latest_frame
    while True:
        try:
            frame = annotated_frame_queue.get(timeout=0.5)
            # IMPORTANT: Copy frame to avoid race conditions with producer
            # The producer may reuse/modify the frame buffer on next iteration
            with latest_frame_lock:
                latest_frame = frame.copy()
            with stats_lock:
                stats["pipeline_running"] = True
        except queue.Empty:
            with stats_lock:
                stats["pipeline_running"] = False
        except Exception as e:
            logger.error(f"Frame consumer error: {e}")

# Start frame consumer thread
frame_consumer_thread = threading.Thread(target=frame_consumer_worker, daemon=True)
frame_consumer_thread.start()

# ============================================
# Video Streaming Function
# ============================================

def _make_loading_frame():
    """Generate a placeholder frame while the pipeline loads."""
    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    cv2.putText(frame, "Loading models...", (120, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    ret, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return buf.tobytes() if ret else None

_loading_frame = _make_loading_frame()

def generate_frames():
    """
    Generator function that yields MJPEG frames for streaming.
    Uses latest_frame instead of consuming from queue to support multiple clients.
    """
    global latest_frame
    frame_count = 0
    start_time = time.time()
    last_frame_id = None
    sent_loading = False

    while True:
        try:
            # Wait for first frame, show loading placeholder
            with latest_frame_lock:
                if latest_frame is None:
                    if not sent_loading and _loading_frame:
                        sent_loading = True
                        yield (b'--frame\r\n'
                               b'Content-Type: image/jpeg\r\n'
                               b'Content-Length: ' + str(len(_loading_frame)).encode() + b'\r\n\r\n' + _loading_frame + b'\r\n')
                    time.sleep(0.05)
                    continue
                # Check frame ID BEFORE copying to detect changes
                frame_id = id(latest_frame)

            # Skip if same frame (avoid sending duplicates)
            if frame_id == last_frame_id:
                time.sleep(0.01)  # Short sleep to avoid busy loop
                continue

            # New frame - copy it for encoding
            with latest_frame_lock:
                frame = latest_frame.copy()
            last_frame_id = frame_id

            # Encode frame as JPEG
            ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ret:
                continue

            frame_bytes = buffer.tobytes()

            # Yield frame in MJPEG format
            yield (b'--frame\r\n'
                   b'Content-Type: image/jpeg\r\n'
                   b'Content-Length: ' + str(len(frame_bytes)).encode() + b'\r\n\r\n' + frame_bytes + b'\r\n')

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

        except Exception as e:
            logger.error(f"[WebServer] Error generating frame: {e}")
            time.sleep(0.1)
            continue

# ============================================
# Helper Functions for Detection Tracking
# ============================================

def add_detection(vehicle_type: str, make_model: str, license_plate: str,
                 location: str = "driveway", status: str = "detected",
                 frame: Optional[np.ndarray] = None, track_id: Optional[int] = None,
                 session_id: Optional[str] = None, bbox: Optional[tuple] = None,
                 vehicle_results: Optional[List[Dict]] = None):
    """
    Add or update a detection event in the history.
    Called by the pipeline when vehicles are detected or their state changes.

    Args:
        vehicle_type: Type of vehicle
        make_model: Make and model classification
        license_plate: License plate text
        location: Location of detection
        status: Detection status (PARKED, PARKING, MOVING, etc.)
        frame: Optional frame image to save as thumbnail
        track_id: Track ID from object tracking (for updating existing entries)
        session_id: Session ID to create unique track identifier
        bbox: Optional bounding box (x1, y1, x2, y2) for annotation
        vehicle_results: Optional vehicle detection results for full annotation
    """
    with detection_history_lock:
        # Create unique track identifier
        unique_track_id = f"{session_id}_{track_id}" if session_id and track_id else None

        # Try to find existing detection for this track
        existing_detection = None
        if unique_track_id:
            for detection in detection_history:
                if detection.get("track_id") == unique_track_id:
                    existing_detection = detection
                    break

        if existing_detection:
            # Update existing detection
            existing_detection["status"] = status
            existing_detection["location"] = location
            existing_detection["timestamp"] = datetime.now().isoformat()

            # Update thumbnail if new frame provided
            if frame is not None:
                # Delete old thumbnail
                if existing_detection.get("thumbnail"):
                    try:
                        old_thumb_path = THUMBNAILS_DIR / existing_detection["thumbnail"]
                        if old_thumb_path.exists():
                            old_thumb_path.unlink()
                    except Exception as e:
                        logger.error(f"[WebServer] Error removing old thumbnail: {e}")

                # Save new thumbnail with annotations
                try:
                    # Annotate frame with bounding box before saving
                    annotated_frame = frame.copy()
                    if bbox is not None and track_id is not None:
                        # Create detection dict for annotator
                        detection_for_annotator = {
                            'bbox': bbox,
                            'cls_name': vehicle_type,
                            'confidence': 1.0,
                            'track_id': track_id
                        }

                        # Determine parking status for color coding
                        parking_status = None
                        if status in ['PARKED', 'PARKING']:
                            parking_status = {
                                'currently_parked': [{
                                    'track_id': track_id,
                                    'state': status
                                }]
                            }

                        # Annotate frame
                        annotated_frame = frame_annotator.annotate_frame(
                            frame=annotated_frame,
                            detections=[detection_for_annotator],
                            vehicle_results=vehicle_results,
                            parking_status=parking_status
                        )

                    thumbnail_filename = f"detection_{existing_detection['id']}_{int(time.time())}.jpg"
                    thumbnail_path = THUMBNAILS_DIR / thumbnail_filename

                    height, width = annotated_frame.shape[:2]
                    target_width = 320
                    target_height = int(height * (target_width / width))
                    thumbnail = cv2.resize(annotated_frame, (target_width, target_height))

                    cv2.imwrite(str(thumbnail_path), thumbnail, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    existing_detection["thumbnail"] = thumbnail_filename
                    logger.info(f"[WebServer] Updated thumbnail: {thumbnail_filename}")
                except Exception as e:
                    logger.error(f"[WebServer] Error saving thumbnail: {e}")

            logger.info(f"[WebServer] Detection updated: {vehicle_type} {make_model} ({license_plate}) - {status}")

            # Broadcast update to connected clients (schedule in event loop)
            if main_event_loop is not None:
                try:
                    asyncio.run_coroutine_threadsafe(
                        manager.broadcast_to_phones({
                            "type": "detection_updated",
                            "detection": {
                                "id": existing_detection["id"],
                                "timestamp": existing_detection["timestamp"],
                                "vehicle_type": existing_detection["vehicle_type"],
                                "make_model": existing_detection["make_model"],
                                "license_plate": existing_detection["license_plate"],
                                "location": existing_detection["location"],
                                "status": existing_detection["status"],
                                "thumbnail": existing_detection["thumbnail"]
                            }
                        }),
                        main_event_loop
                    )
                except Exception as e:
                    logger.error(f"[WebServer] Error broadcasting update: {e}")
        else:
            # Create new detection
            detection_id = len(detection_history) + 1
            thumbnail_filename = None

            # Save thumbnail if frame provided
            if frame is not None:
                try:
                    # Annotate frame with bounding box before saving
                    annotated_frame = frame.copy()
                    if bbox is not None and track_id is not None:
                        # Create detection dict for annotator
                        detection_for_annotator = {
                            'bbox': bbox,
                            'cls_name': vehicle_type,
                            'confidence': 1.0,
                            'track_id': track_id
                        }

                        # Determine parking status for color coding
                        parking_status = None
                        if status in ['PARKED', 'PARKING']:
                            parking_status = {
                                'currently_parked': [{
                                    'track_id': track_id,
                                    'state': status
                                }]
                            }

                        # Annotate frame
                        annotated_frame = frame_annotator.annotate_frame(
                            frame=annotated_frame,
                            detections=[detection_for_annotator],
                            vehicle_results=vehicle_results,
                            parking_status=parking_status
                        )

                    thumbnail_filename = f"detection_{detection_id}_{int(time.time())}.jpg"
                    thumbnail_path = THUMBNAILS_DIR / thumbnail_filename

                    # Resize frame to reasonable thumbnail size (320x180)
                    height, width = annotated_frame.shape[:2]
                    target_width = 320
                    target_height = int(height * (target_width / width))
                    thumbnail = cv2.resize(annotated_frame, (target_width, target_height))

                    # Save as JPEG
                    cv2.imwrite(str(thumbnail_path), thumbnail, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    logger.info(f"[WebServer] Saved thumbnail: {thumbnail_filename}")
                except Exception as e:
                    logger.error(f"[WebServer] Error saving thumbnail: {e}")
                    thumbnail_filename = None

            # Generate UUID for database
            db_detection_id = str(uuid.uuid4())
            timestamp_iso = datetime.now().isoformat()

            detection = {
                "id": detection_id,
                "db_id": db_detection_id,  # Also store DB UUID
                "timestamp": timestamp_iso,
                "vehicle_type": vehicle_type,
                "make_model": make_model,
                "license_plate": license_plate,
                "location": location,
                "status": status,
                "thumbnail": thumbnail_filename,
                "track_id": unique_track_id  # Store track_id for future updates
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
                        logger.error(f"[WebServer] Error removing old thumbnail: {e}")

            # Save to database with deduplication
            try:
                conn = sqlite3.connect(DB_PATH)
                cursor = conn.cursor()

                # Check for duplicates in last 5 minutes (only if license plate exists)
                should_save = True
                if license_plate and license_plate != "No plate":
                    five_minutes_ago = (datetime.now() - timedelta(minutes=5)).isoformat()
                    cursor.execute("""
                        SELECT id FROM detections
                        WHERE license_plate = ?
                          AND timestamp >= ?
                        ORDER BY timestamp DESC
                        LIMIT 1
                    """, (license_plate, five_minutes_ago))

                    if cursor.fetchone():
                        should_save = False
                        logger.info(f"[WebServer] Skipping duplicate detection for plate: {license_plate}")

                if should_save:
                    # Prepare thumbnail as base64 and copy file with database UUID
                    image_base64 = None
                    if thumbnail_filename:
                        try:
                            thumbnail_path = THUMBNAILS_DIR / thumbnail_filename
                            if thumbnail_path.exists():
                                # Read thumbnail for base64 encoding
                                with open(thumbnail_path, 'rb') as f:
                                    thumbnail_data = f.read()
                                    image_base64 = base64.b64encode(thumbnail_data).decode('utf-8')

                                # Also save thumbnail with database UUID for frontend access
                                db_thumbnail_path = THUMBNAILS_DIR / f"{db_detection_id}.jpg"
                                with open(db_thumbnail_path, 'wb') as f:
                                    f.write(thumbnail_data)
                        except Exception as e:
                            logger.error(f"[WebServer] Error encoding thumbnail: {e}")

                    # Insert into database
                    cursor.execute("""
                        INSERT INTO detections (
                            id, timestamp, vehicle_make_model, license_plate,
                            scene_description, image_base64, bounding_box,
                            approval_status, action_type
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'N/A', 'none')
                    """, (
                        db_detection_id,
                        timestamp_iso,
                        f"{vehicle_type} {make_model}".strip(),
                        license_plate if license_plate else "No plate",
                        f"{vehicle_type} detected at {location} - {status}",
                        image_base64,
                        json.dumps({"x1": bbox[0], "y1": bbox[1], "x2": bbox[2], "y2": bbox[3]}) if bbox else None
                    ))

                    conn.commit()
                    logger.info(f"[WebServer] Saved to database: {db_detection_id}")

                conn.close()
            except Exception as e:
                logger.error(f"[WebServer] Error saving to database: {e}")

            logger.info(f"[WebServer] Detection added: {vehicle_type} {make_model} ({license_plate}) - {status}")

            # Broadcast new detection to connected clients (schedule in event loop)
            if main_event_loop is not None:
                try:
                    asyncio.run_coroutine_threadsafe(
                        manager.broadcast_to_phones({
                            "type": "detection_added",
                            "detection": {
                                "id": detection["id"],
                                "timestamp": detection["timestamp"],
                                "vehicle_type": detection["vehicle_type"],
                                "make_model": detection["make_model"],
                                "license_plate": detection["license_plate"],
                                "location": detection["location"],
                                "status": detection["status"],
                                "thumbnail": detection["thumbnail"]
                            }
                        }),
                        main_event_loop
                    )
                except Exception as e:
                    logger.error(f"[WebServer] Error broadcasting new detection: {e}")

        # Update stats
        with stats_lock:
            stats["detections"] = len(detection_history)

# ============================================
# Web Interface
# ============================================

@app.get('/')
async def index():
    """Serve the main web interface."""
    return FileResponse('static/index.html')

@app.get('/manifest.json')
async def manifest():
    return FileResponse('static/manifest.json', media_type='application/manifest+json')

@app.get('/sw.js')
async def service_worker():
    return FileResponse('static/sw.js', media_type='application/javascript')

# ============================================
# Video Streaming Endpoints
# ============================================

@app.get('/video_feed')
async def video_feed():
    """Video streaming route. Returns MJPEG stream."""
    return StreamingResponse(
        generate_frames(),
        media_type='multipart/x-mixed-replace; boundary=frame'
    )

@app.get('/api/stream')
async def api_stream():
    """
    GET /api/stream
    Alias for /video_feed for API consistency.
    """
    return await video_feed()

# ============================================
# Authentication Endpoints
# ============================================

@app.post('/api/login')
async def api_login(request: LoginRequest):
    """
    POST /api/login
    Login endpoint - verify password and return session token.

    Request body:
    {
        "password": "string"
    }

    Response:
    {
        "success": true,
        "token": "string"
    }
    """
    if not verify_password(request.password):
        logger.warning(f"Failed login attempt")
        raise HTTPException(status_code=401, detail="Invalid password")

    # Generate token (stored automatically with timestamp)
    token = generate_token()
    logger.info(f"Successful login - token generated: {token[:20]}... | Total tokens: {len(VALID_TOKENS)}")

    return {
        "success": True,
        "token": token
    }

# ============================================
# Status & Stats Endpoints
# ============================================

@app.get('/stats')
async def get_stats():
    """Return current streaming statistics as JSON (legacy endpoint)."""
    with stats_lock:
        return stats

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

@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "connections": {
            "phones": len(manager.phone_connections),
            "cv_backend": manager.cv_backend is not None
        }
    }

# ============================================
# Detection Endpoints (CV Backend Legacy)
# ============================================

@app.get('/api/detections')
async def api_detections(limit: int = 20, hours: int = 24):
    """
    GET /api/detections?limit=10&hours=24
    Returns recent detection events from database.

    Query params:
    - limit: Max number of detections to return (default: 20)
    - hours: Time window in hours (default: 24)

    Response:
    {
        "detections": [
            {
                "id": str,
                "timestamp": str,
                "vehicle_type": str,
                "make_model": str,
                "license_plate": str,
                "location": str,
                "status": str,
                "approval_status": str,
                "thumbnail": str
            }
        ],
        "total": int,
        "limit": limit
    }
    """
    cutoff_time = (datetime.now() - timedelta(hours=hours)).isoformat()

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, timestamp, vehicle_make_model, license_plate,
               scene_description, approval_status, action_status
        FROM detections
        WHERE timestamp > ?
        ORDER BY timestamp DESC
        LIMIT ?
    """, (cutoff_time, limit))

    rows = cursor.fetchall()
    cursor.execute("SELECT COUNT(*) FROM detections WHERE timestamp > ?", (cutoff_time,))
    total = cursor.fetchone()[0]
    conn.close()

    detections = []
    for row in rows:
        vehicle_make_model = row[2] or ""

        # Generate thumbnail filename from detection ID
        thumbnail = f"{row[0]}.jpg"

        detections.append({
            "id": row[0],
            "timestamp": row[1],
            "vehicle_type": "Vehicle",  # Default to Vehicle
            "make_model": vehicle_make_model,
            "license_plate": row[3] or "No plate detected",
            "location": "driveway",  # Default location
            "status": row[6] or "DETECTED",  # action_status or default
            "approval_status": row[5],  # approval_status (pending/approved/rejected)
            "thumbnail": thumbnail
        })

    return {
        "detections": detections,
        "total": total,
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

# ============================================
# Settings Endpoints
# ============================================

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

# ============================================
# Approval Workflow Endpoints (Database-backed)
# ============================================

@app.post("/api/detections")
async def create_detection(detection: DetectionCreate):
    """
    Submit a new detection from CV backend.
    Stores in DB and broadcasts to phone clients.
    Deduplicates by license plate - only creates new track if vehicle not seen in last 5 minutes.
    """
    detection_id = str(uuid.uuid4())
    timestamp = detection.timestamp or datetime.utcnow().isoformat()

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # DEDUPLICATION: Check if this license plate was detected in the last 5 minutes
    if detection.license_plate:
        five_minutes_ago = (datetime.now() - timedelta(minutes=5)).isoformat()

        cursor.execute("""
            SELECT id FROM detections
            WHERE license_plate = ?
              AND timestamp >= ?
            ORDER BY timestamp DESC
            LIMIT 1
        """, (detection.license_plate, five_minutes_ago))

        existing = cursor.fetchone()

        if existing:
            conn.close()
            logger.info(f"Skipping duplicate detection for plate: {detection.license_plate} (seen within 5 min)")
            return {
                "success": True,
                "detection_id": existing[0],
                "message": "Duplicate track - skipped",
                "deduplicated": True
            }

    # Not a duplicate - create new track/detection
    cursor.execute("""
        INSERT INTO detections (
            id, timestamp, vehicle_make_model, license_plate,
            scene_description, image_base64, raw_image_base64, bounding_box,
            approval_status, action_type
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', 'file_311')
    """, (
        detection_id,
        timestamp,
        detection.vehicle_make_model,
        detection.license_plate,
        detection.scene_description,
        detection.image_base64,
        detection.raw_image_base64,
        json.dumps(detection.bounding_box) if detection.bounding_box else None
    ))

    conn.commit()
    conn.close()

    # Save thumbnail to disk
    if detection.image_base64:
        try:
            # Decode base64 image
            image_data = base64.b64decode(detection.image_base64)

            # Save thumbnail with detection ID as filename
            thumbnail_dir = Path("static/thumbnails")
            thumbnail_dir.mkdir(parents=True, exist_ok=True)
            thumbnail_path = thumbnail_dir / f"{detection_id}.jpg"

            with open(thumbnail_path, "wb") as f:
                f.write(image_data)

            logger.info(f"Saved thumbnail: {thumbnail_path}")
        except Exception as e:
            logger.error(f"Failed to save thumbnail for {detection_id}: {e}")

    # Broadcast to phone clients
    detection_data = {
        "id": detection_id,
        "timestamp": timestamp,
        "vehicle_make_model": detection.vehicle_make_model,
        "license_plate": detection.license_plate,
        "scene_description": detection.scene_description,
        "image_base64": detection.image_base64,
        "bounding_box": detection.bounding_box,
        "approval_status": "pending"
    }

    await manager.broadcast_to_phones({
        "type": "new_detection",
        "detection": detection_data
    })

    logger.info(f"New detection created: {detection_id} - {detection.vehicle_make_model}")

    return {
        "success": True,
        "detection_id": detection_id,
        "detection": detection_data
    }

@app.get("/api/detections/pending")
async def get_pending_detections(limit: int = 50):
    """Get all pending detections for initial PWA load (last 2 hours only)."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Only show pending detections from last 2 hours
    two_hours_ago = (datetime.now() - timedelta(hours=2)).isoformat()

    cursor.execute("""
        SELECT id, timestamp, vehicle_make_model, license_plate,
               scene_description, image_base64, raw_image_base64, bounding_box, approval_status
        FROM detections
        WHERE approval_status = 'pending'
          AND timestamp >= ?
        ORDER BY timestamp DESC
        LIMIT ?
    """, (two_hours_ago, limit))

    rows = cursor.fetchall()
    conn.close()

    detections = []
    for row in rows:
        detections.append({
            "id": row[0],
            "timestamp": row[1],
            "vehicle_make_model": row[2],
            "license_plate": row[3],
            "scene_description": row[4],
            "image_base64": row[5],
            "raw_image_base64": row[6],
            "bounding_box": json.loads(row[7]) if row[7] else None,
            "approval_status": row[8]
        })

    return {"detections": detections, "total": len(detections)}

@app.get("/api/detections/history")
async def get_detection_history(limit: int = 50):
    """Get detection history (all detections, not just pending)."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, timestamp, vehicle_make_model, license_plate,
               scene_description, image_base64, raw_image_base64, bounding_box, approval_status
        FROM detections
        ORDER BY timestamp DESC
        LIMIT ?
    """, (limit,))

    rows = cursor.fetchall()
    conn.close()

    detections = []
    for row in rows:
        detections.append({
            "id": row[0],
            "timestamp": row[1],
            "vehicle_make_model": row[2],
            "license_plate": row[3],
            "scene_description": row[4],
            "image_base64": row[5],
            "raw_image_base64": row[6],
            "bounding_box": json.loads(row[7]) if row[7] else None,
            "approval_status": row[8]
        })

    return {"detections": detections, "total": len(detections)}

@app.post("/api/detections/{detection_id}/approve")
async def approve_detection(detection_id: str):
    """
    User approves a detection.
    Updates DB and sends approval to CV backend via WebSocket.
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Check if detection exists and is pending
    cursor.execute("SELECT id, approval_status FROM detections WHERE id = ?", (detection_id,))
    row = cursor.fetchone()

    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Detection not found")

    if row[1] != "pending":
        conn.close()
        raise HTTPException(status_code=400, detail=f"Detection already {row[1]}")

    # Update to approved
    cursor.execute("""
        UPDATE detections
        SET approval_status = 'approved', approved_at = ?
        WHERE id = ?
    """, (datetime.utcnow().isoformat(), detection_id))

    # Get full detection data
    cursor.execute("""
        SELECT id, timestamp, vehicle_make_model, license_plate,
               scene_description, image_base64, raw_image_base64, bounding_box
        FROM detections WHERE id = ?
    """, (detection_id,))

    detection_row = cursor.fetchone()
    conn.commit()
    conn.close()

    detection_data = {
        "id": detection_row[0],
        "timestamp": detection_row[1],
        "vehicle_make_model": detection_row[2],
        "license_plate": detection_row[3],
        "scene_description": detection_row[4],
        "image_base64": detection_row[5],
        "raw_image_base64": detection_row[6],
        "bounding_box": json.loads(detection_row[7]) if detection_row[7] else None
    }

    # Send to CV backend
    sent = await manager.send_to_cv_backend({
        "type": "approval",
        "detection_id": detection_id,
        "action_type": "file_311",
        "detection": detection_data
    })

    if not sent:
        # CV backend not connected, queue for later
        logger.warning(f"CV backend offline, approval for {detection_id} not sent")

    # Broadcast status update to phones
    await manager.broadcast_to_phones({
        "type": "status_update",
        "detection_id": detection_id,
        "status": "approved",
        "message": "Approved by user"
    })

    logger.info(f"Detection approved: {detection_id}")

    return {"success": True, "status": "approved", "cv_backend_notified": sent}

@app.post("/api/detections/{detection_id}/reject")
async def reject_detection(detection_id: str):
    """User rejects a detection."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("SELECT approval_status FROM detections WHERE id = ?", (detection_id,))
    row = cursor.fetchone()

    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Detection not found")

    cursor.execute("""
        UPDATE detections
        SET approval_status = 'rejected', approved_at = ?
        WHERE id = ?
    """, (datetime.utcnow().isoformat(), detection_id))

    conn.commit()
    conn.close()

    # Broadcast to phones
    await manager.broadcast_to_phones({
        "type": "status_update",
        "detection_id": detection_id,
        "status": "rejected",
        "message": "Rejected by user"
    })

    logger.info(f"Detection rejected: {detection_id}")

    return {"success": True, "status": "rejected"}

@app.post("/api/actions/{detection_id}/complete")
async def action_complete(detection_id: str, result: ActionResult):
    """CV backend reports action completion."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE detections
        SET action_status = 'completed',
            action_result = ?,
            action_attempted_at = ?,
            approval_status = 'completed'
        WHERE id = ?
    """, (
        json.dumps(result.result) if result.result else None,
        datetime.utcnow().isoformat(),
        detection_id
    ))

    conn.commit()
    conn.close()

    # Broadcast completion to phones
    await manager.broadcast_to_phones({
        "type": "completed",
        "detection_id": detection_id,
        "status": "completed",
        "result": result.result or {}
    })

    logger.info(f"Action completed for {detection_id}")

    return {"success": True}

@app.post("/api/actions/{detection_id}/failed")
async def action_failed(detection_id: str, result: ActionResult):
    """CV backend reports action failure."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        UPDATE detections
        SET action_status = 'failed',
            action_result = ?,
            action_attempted_at = ?,
            approval_status = 'failed'
        WHERE id = ?
    """, (
        json.dumps(result.result) if result.result else None,
        datetime.utcnow().isoformat(),
        detection_id
    ))

    conn.commit()
    conn.close()

    # Broadcast failure to phones
    await manager.broadcast_to_phones({
        "type": "status_update",
        "detection_id": detection_id,
        "status": "failed",
        "message": result.result.get("error", "Action failed") if result.result else "Action failed"
    })

    logger.error(f"Action failed for {detection_id}: {result.result}")

    return {"success": True}

# ============================================
# WebSocket Endpoints
# ============================================

@app.websocket("/ws/detections")
async def websocket_detections(websocket: WebSocket):
    """
    WebSocket for phone clients.
    Receives: new detections, status updates, completions.
    """
    await manager.connect_phone(websocket)

    try:
        while True:
            # Keep connection alive, accept ping/pong
            data = await websocket.receive_text()

            # Handle client messages (ping, etc.)
            if data == "ping":
                await websocket.send_text("pong")

    except WebSocketDisconnect:
        await manager.disconnect_phone(websocket)
    except Exception as e:
        logger.error(f"Phone WebSocket error: {e}")
        await manager.disconnect_phone(websocket)

@app.websocket("/ws/actions")
async def websocket_actions(websocket: WebSocket):
    """
    WebSocket for CV backend.
    Receives: approvals from users.
    """
    await manager.connect_cv_backend(websocket)

    try:
        while True:
            # Keep connection alive
            data = await websocket.receive_text()

            if data == "ping":
                await websocket.send_text("pong")

    except WebSocketDisconnect:
        await manager.disconnect_cv_backend()
    except Exception as e:
        logger.error(f"CV backend WebSocket error: {e}")
        await manager.disconnect_cv_backend()

# ============================================
# Export for use by pipeline
# ============================================

__all__ = ['app', 'annotated_frame_queue', 'add_detection', 'run_server']

# ============================================
# Server Entry Point
# ============================================

def run_server(host='0.0.0.0', port=8000, debug=False):
    """
    Run the FastAPI web server using uvicorn.

    Args:
        host: Host address to bind to (default: 0.0.0.0 for all interfaces)
        port: Port number (default: 8000)
        debug: Enable debug mode (reloading, etc.)
    """
    logger.info(f"Starting Unified Backend on http://{host}:{port}")
    logger.info(f"Access the web UI at http://localhost:{port}")
    logger.info(f"Access video feed at http://localhost:{port}/video_feed")

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info" if not debug else "debug",
        access_log=True
    )

if __name__ == "__main__":
    # Standalone mode - for testing without the pipeline
    logger.info("Running in standalone test mode")
    logger.info("NOTE: No frames will appear without the pipeline running")
    run_server(debug=False)
