#!/usr/bin/env python3
"""
API Backend for Driveway Vision - Real-time Approval Workflow

Manages WebSocket connections between CV backend and PWA clients.
Handles detection submission, approval workflow, and action tracking.
"""
import asyncio
import json
import logging
import os
import secrets
import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Set

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request, Header
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel

# Load environment variables from .env file
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# Database path
DB_PATH = Path("detections.db")

# Authentication
APP_PASSWORD = os.getenv("APP_PASSWORD", "driveway2024")
VALID_TOKENS: Set[str] = set()  # Active session tokens

def generate_token() -> str:
    """Generate a secure random token."""
    return secrets.token_urlsafe(32)

def verify_password(password: str) -> bool:
    """Verify password against configured password."""
    return password == APP_PASSWORD

def is_valid_token(token: Optional[str]) -> bool:
    """Check if token is valid."""
    return token is not None and token in VALID_TOKENS

# WebSocket connection pools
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


# Database initialization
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


# Pydantic models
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


# FastAPI app with lifespan
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup."""
    init_db()
    yield


app = FastAPI(title="Driveway Vision API", lifespan=lifespan)


# Authentication middleware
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


# Login model
class LoginRequest(BaseModel):
    password: str


# REST API Endpoints
@app.post("/api/login")
async def login(request: LoginRequest):
    """
    Login endpoint - verify password and return session token.
    """
    if not verify_password(request.password):
        logger.warning(f"Failed login attempt")
        raise HTTPException(status_code=401, detail="Invalid password")

    # Generate and store token
    token = generate_token()
    VALID_TOKENS.add(token)
    logger.info(f"Successful login - token generated: {token[:20]}... | Total tokens: {len(VALID_TOKENS)}")

    return {
        "success": True,
        "token": token
    }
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


# WebSocket endpoints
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


# Health check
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
# Proxy endpoints to CV backend (port 8000)
# ============================================

CV_BACKEND_URL = "http://localhost:8000"

@app.get("/video_feed")
async def proxy_video_feed():
    """Proxy video feed from CV backend."""
    async def generate():
        # Use a longer timeout for streaming video
        # Add keepalive for Cloudflare tunnel compatibility
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("GET", f"{CV_BACKEND_URL}/video_feed") as response:
                async for chunk in response.aiter_raw():
                    yield chunk

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"  # Disable nginx buffering if behind proxy
        }
    )

@app.get("/api/detections")
async def proxy_detections(limit: int = 50, hours: int = 24):
    """Proxy detection history from CV backend."""
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{CV_BACKEND_URL}/api/detections",
            params={"limit": limit, "hours": hours}
        )
        return JSONResponse(content=response.json())

@app.get("/api/status")
async def proxy_status():
    """Proxy status from CV backend."""
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{CV_BACKEND_URL}/api/status")
        return JSONResponse(content=response.json())

@app.get("/stats")
async def proxy_stats():
    """Proxy stats from CV backend."""
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{CV_BACKEND_URL}/stats")
        return JSONResponse(content=response.json())

@app.get("/static/thumbnails/{filename}")
async def proxy_thumbnail(filename: str):
    """Proxy thumbnail image from CV backend."""
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{CV_BACKEND_URL}/static/thumbnails/{filename}")
        return StreamingResponse(
            iter([response.content]),
            media_type=response.headers.get("content-type", "image/jpeg")
        )


# Serve static PWA files (MUST be last - catches all unmatched routes)
app.mount("/", StaticFiles(directory="static", html=True), name="static")


if __name__ == "__main__":
    uvicorn.run(
        "api_server:app",
        host="0.0.0.0",
        port=5000,
        log_level="info",
        reload=False
    )
