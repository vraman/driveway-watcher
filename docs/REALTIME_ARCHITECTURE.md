# Driveway Watcher - Real-time Approval Workflow Architecture

This document describes the real-time, human-in-the-loop approval workflow using WebSocket communication.

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Data Flow](#data-flow)
- [WebSocket Communication](#websocket-communication)
- [API Endpoints](#api-endpoints)
- [Database Schema](#database-schema)
- [Frontend Components](#frontend-components)
- [Getting Started](#getting-started)
- [Testing](#testing)
- [Troubleshooting](#troubleshooting)

## Overview

The real-time approval workflow enables instant, bidirectional communication between:

1. **CV Backend (Laptop)** - Detects vehicles and processes 311 reports
2. **API Backend (Server)** - Central hub for WebSocket and REST communication
3. **PWA (Mobile)** - User interface for approving/rejecting detections

### Key Features

- **Real-time Updates** - No polling, instant WebSocket communication
- **Two-Way Communication** - User approvals trigger CV backend actions
- **Auto-Reconnection** - Robust WebSocket handling with exponential backoff
- **Mobile-First** - Responsive PWA optimized for iPhone/Android
- **Offline Resilience** - Queues actions when connections are lost

## Architecture

```
┌─────────────────┐         ┌──────────────────┐         ┌─────────────────┐
│                 │         │                  │         │                 │
│  CV Backend     │ ◄─────► │  API Backend     │ ◄─────► │  PWA (Mobile)   │
│  (Laptop)       │         │  (Server)        │         │  (Phone)        │
│                 │         │                  │         │                 │
│  Port 8000      │         │  Port 5000       │         │  Browser        │
│                 │         │                  │         │                 │
└─────────────────┘         └──────────────────┘         └─────────────────┘
      │                              │                            │
      │ - Detects vehicles           │ - WebSocket hub            │ - Two tabs:
      │ - Submits detections         │ - SQLite DB                │   1. Live video
      │ - Files 311 reports          │ - REST API                 │   2. Approvals
      │ - WebSocket for approvals    │ - Broadcasts updates       │ - Approve/Reject
      │                              │                            │ - Real-time status
```

## Data Flow

### 1. Detection Submission

```
CV Backend                   API Backend                    PWA
    │                             │                          │
    │  POST /api/detections       │                          │
    ├────────────────────────────>│                          │
    │                             │                          │
    │                             │  Store in DB             │
    │                             │  (approval_status=pending)
    │                             │                          │
    │                             │  WS: new_detection       │
    │                             ├─────────────────────────>│
    │                             │                          │
    │                             │                          │  Show in UI
    │                             │                          │  Notification
```

### 2. User Approval

```
PWA                          API Backend                    CV Backend
    │                             │                          │
    │  POST /api/detections/:id/approve                      │
    ├────────────────────────────>│                          │
    │                             │                          │
    │                             │  Update DB (approved)    │
    │                             │                          │
    │                             │  WS: approval            │
    │                             ├─────────────────────────>│
    │                             │                          │
    │                             │                          │  File 311 Report
    │                             │                          │
    │                             │  POST /api/actions/:id/complete
    │                             │<─────────────────────────┤
    │                             │                          │
    │  WS: completed              │                          │
    │<────────────────────────────┤                          │
    │                             │                          │
    │  Show success notification  │                          │
```

### 3. Status Updates

All status changes are broadcast via WebSocket to connected clients:

- `pending` → Detection awaiting approval
- `approved` → User approved, queued for action
- `filing` → 311 report being filed
- `completed` → 311 report successfully filed
- `failed` → 311 filing failed
- `rejected` → User rejected detection

## WebSocket Communication

### API Backend → PWA (`/ws/detections`)

#### New Detection
```json
{
  "type": "new_detection",
  "detection": {
    "id": "uuid-here",
    "timestamp": "2025-11-08T10:30:00Z",
    "vehicle_make_model": "Tesla Model 3",
    "license_plate": "ABC123",
    "scene_description": "Gray sedan blocking driveway",
    "image_base64": "base64-encoded-image",
    "bounding_box": {"x": 100, "y": 100, "w": 200, "h": 200},
    "approval_status": "pending"
  }
}
```

#### Status Update
```json
{
  "type": "status_update",
  "detection_id": "uuid-here",
  "status": "filing",
  "message": "Filing 311 report..."
}
```

#### Completion
```json
{
  "type": "completed",
  "detection_id": "uuid-here",
  "status": "completed",
  "result": {
    "confirmation_number": "123456",
    "filed_at": "2025-11-08T10:35:00Z"
  }
}
```

### API Backend → CV Backend (`/ws/actions`)

#### Approval
```json
{
  "type": "approval",
  "detection_id": "uuid-here",
  "action_type": "file_311",
  "detection": {
    "id": "uuid-here",
    "vehicle_make_model": "Tesla Model 3",
    "license_plate": "ABC123",
    "scene_description": "Gray sedan blocking driveway",
    "image_base64": "base64-encoded-image",
    "timestamp": "2025-11-08T10:30:00Z"
  }
}
```

### Connection Management

Both clients implement:
- **Auto-reconnection** with exponential backoff (1s → 30s max)
- **Ping/pong** keep-alive every 30 seconds
- **Connection status** indicators in UI
- **Message queueing** during disconnection

## API Endpoints

### Detection Management

#### `POST /api/detections`
Submit new detection from CV backend.

**Request:**
```json
{
  "vehicle_make_model": "Tesla Model 3",
  "license_plate": "ABC123",
  "scene_description": "Gray sedan blocking driveway",
  "image_base64": "base64-encoded-jpeg",
  "bounding_box": {"x": 100, "y": 100, "w": 200, "h": 200},
  "timestamp": "2025-11-08T10:30:00Z"
}
```

**Response:**
```json
{
  "success": true,
  "detection_id": "uuid-here",
  "detection": { ... }
}
```

#### `GET /api/detections/pending`
Get all pending detections (for initial PWA load).

**Query Parameters:**
- `limit` (int): Max results (default: 50)

**Response:**
```json
{
  "detections": [ ... ],
  "total": 5
}
```

#### `POST /api/detections/:id/approve`
Approve a detection (triggers 311 filing).

**Response:**
```json
{
  "success": true,
  "status": "approved",
  "cv_backend_notified": true
}
```

#### `POST /api/detections/:id/reject`
Reject a detection (no action taken).

**Response:**
```json
{
  "success": true,
  "status": "rejected"
}
```

### Action Reporting

#### `POST /api/actions/:id/complete`
CV backend reports successful action completion.

**Request:**
```json
{
  "detection_id": "uuid-here",
  "status": "completed",
  "result": {
    "confirmation_number": "123456",
    "filed_at": "2025-11-08T10:35:00Z"
  }
}
```

#### `POST /api/actions/:id/failed`
CV backend reports action failure.

**Request:**
```json
{
  "detection_id": "uuid-here",
  "status": "failed",
  "result": {
    "error": "Form submission timeout"
  }
}
```

### Health & Status

#### `GET /api/health`
Health check endpoint.

**Response:**
```json
{
  "status": "healthy",
  "connections": {
    "phones": 2,
    "cv_backend": true
  }
}
```

## Database Schema

```sql
CREATE TABLE detections (
    id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    vehicle_make_model TEXT,
    license_plate TEXT,
    scene_description TEXT,
    image_base64 TEXT,
    bounding_box TEXT,  -- JSON

    -- Approval workflow
    requires_approval INTEGER DEFAULT 1,
    approval_status TEXT DEFAULT 'pending',
    approved_at TEXT,

    -- Action tracking
    action_type TEXT DEFAULT 'file_311',
    action_status TEXT,
    action_result TEXT,  -- JSON
    action_attempted_at TEXT,

    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_approval_status ON detections(approval_status);
CREATE INDEX idx_timestamp ON detections(timestamp DESC);
```

## Frontend Components

### Tab 1: Live View

- **Video Feed** - Real-time annotated frames from CV backend
- **FPS Counter** - Current frame rate
- **Connection Status** - WebSocket connection indicator

**WebSocket:** Connects to `ws://laptop-ip:8000/ws/video`

### Tab 2: Approvals

- **Pending List** - Scrollable cards of detections
- **Detection Cards** - Show vehicle info, image, timestamp
- **Action Buttons** - Approve (green) or Reject (red)
- **Status Updates** - Real-time status badges

**WebSocket:** Connects to `ws://api-server:5000/ws/detections`

### Features

- **Pull-to-refresh** - Reload approvals list
- **Toast notifications** - Status updates, errors
- **Haptic feedback** - Vibration on approve/reject
- **Browser notifications** - New detections
- **Auto-reconnect** - Handles network issues

## Getting Started

### 1. Install Dependencies

```bash
uv sync
```

### 2. Configure Environment

Create or update `.env`:

```bash
# API Backend
API_BACKEND_URL=http://localhost:5000

# CV Backend
CV_BACKEND_URL=http://localhost:8000

# ... existing SF311, email config ...
```

### 3. Start All Services

```bash
chmod +x start_all.sh
./start_all.sh
```

This starts:
- API Backend on port 5000
- CV Backend on port 8000

### 4. Access PWA

**On iPhone:**

1. Find your laptop IP: `ipconfig getifaddr en0` (macOS) or `hostname -I` (Linux)
2. Open Safari on iPhone
3. Navigate to: `http://YOUR-LAPTOP-IP:5000`
4. Add to Home Screen for full PWA experience

**On Desktop:**

Navigate to: `http://localhost:5000`

## Testing

### Test Detection Submission

```bash
curl -X POST http://localhost:5000/api/detections \
  -H "Content-Type: application/json" \
  -d '{
    "vehicle_make_model": "Tesla Model 3",
    "license_plate": "TEST123",
    "scene_description": "Test vehicle in driveway",
    "timestamp": "2025-11-08T10:30:00Z"
  }'
```

### Test WebSocket Connection

```bash
# Install wscat if needed
npm install -g wscat

# Connect to detections WebSocket
wscat -c ws://localhost:5000/ws/detections

# Connect to actions WebSocket
wscat -c ws://localhost:5000/ws/actions
```

### Monitor Logs

```bash
# API Backend
tail -f logs/api_server.log

# CV Backend
tail -f logs/cv_backend.log

# Database
sqlite3 detections.db "SELECT * FROM detections ORDER BY created_at DESC LIMIT 10;"
```

## Troubleshooting

### WebSocket Won't Connect

**Symptoms:** Connection status shows "Reconnecting..."

**Solutions:**
1. Check firewall settings
2. Ensure both services are running: `./start_all.sh`
3. Verify network connectivity
4. Check logs for errors
5. Try restarting services

### Detections Not Appearing

**Symptoms:** No cards in approvals tab

**Solutions:**
1. Check API backend is receiving detections: `curl http://localhost:5000/api/detections/pending`
2. Verify WebSocket connection in browser console (F12)
3. Check CV backend is submitting detections
4. Look for errors in `logs/api_server.log`

### Approval Not Triggering 311 Filing

**Symptoms:** Status stays "approved", never goes to "filing"

**Solutions:**
1. Check CV backend WebSocket connection: Look for "Connected to API WebSocket" in logs
2. Verify CV backend is listening for approvals
3. Check `logs/cv_backend.log` for errors
4. Test WebSocket: `wscat -c ws://localhost:5000/ws/actions`

### PWA Not Installing on iPhone

**Symptoms:** Can't find "Add to Home Screen"

**Solutions:**
1. Must use Safari browser (not Chrome)
2. Clear Safari cache and try again
3. Ensure you're on HTTPS (or localhost/local IP is allowed)
4. Check manifest.json is accessible: `http://localhost:5000/manifest.json`

### Database Locked Error

**Symptoms:** SQLite database locked errors in logs

**Solutions:**
1. Close any open database connections
2. Restart services: `./start_all.sh`
3. If persists, delete `detections.db` and restart (loses history)

## Production Deployment

For production deployment to cloud:

1. **Update URLs** in `.env`:
   ```bash
   API_BACKEND_URL=https://your-api-domain.com
   CV_BACKEND_URL=ws://laptop-local-ip:8000  # Keep local for CV backend
   ```

2. **SSL/TLS** for API backend:
   - Use Let's Encrypt or cloud provider SSL
   - Update WebSocket to `wss://`

3. **Database**:
   - Consider PostgreSQL for production
   - Add backups

4. **Authentication**:
   - Add API keys for CV backend
   - Add user authentication for PWA

5. **Monitoring**:
   - Add logging service
   - Set up alerts for disconnections
   - Monitor DB size

## Future Enhancements

- [ ] Multiple CV backend support (multiple cameras)
- [ ] WebRTC for lower-latency video
- [ ] User authentication
- [ ] Detection history/analytics
- [ ] Batch approval (approve multiple at once)
- [ ] Scheduled approvals (auto-approve at certain times)
- [ ] SMS notifications
- [ ] Native mobile app (iOS/Android)

## Architecture Benefits

1. **Scalable** - Can add more PWA clients easily
2. **Resilient** - Auto-reconnection handles network issues
3. **Responsive** - WebSocket provides instant updates
4. **Maintainable** - Clear separation of concerns
5. **Cloud-ready** - Easy to move API backend to cloud
6. **Extensible** - Can add new action types beyond 311

## Support

For issues or questions:

1. Check this documentation
2. Review logs in `logs/` directory
3. Test with `curl` and `wscat`
4. Check browser console (F12)
5. Verify network connectivity
