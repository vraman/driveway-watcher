# Real-time Approval Workflow

The approval workflow uses WebSocket communication between the CV pipeline, FastAPI server, and PWA clients — all running on port 8000.

## Data Flow

### Detection → Approval → Filing

```
CV Pipeline                  FastAPI Server                 PWA (Phone)
    │                             │                          │
    │  POST /api/detections       │                          │
    ├────────────────────────────>│  Store (pending)         │
    │                             ├─────────────────────────>│  WS: new_detection
    │                             │                          │
    │                             │  POST /approve           │
    │                             │<─────────────────────────┤  User taps Approve
    │                             │                          │
    │  WS: approval               │                          │
    │<────────────────────────────┤                          │
    │                             │                          │
    │  File 311 → complete        │                          │
    ├────────────────────────────>│  WS: completed          │
    │                             ├─────────────────────────>│  Show success
```

### Status Transitions

`pending` → `approved` → `filing` → `completed`
                                   → `failed`
`pending` → `rejected`

## WebSocket Channels

### `/ws/detections` (Server → PWA)

New detection:
```json
{
  "type": "new_detection",
  "detection": {
    "id": "uuid",
    "vehicle_make_model": "Tesla Model 3",
    "license_plate": "ABC123",
    "scene_description": "Sedan blocking driveway",
    "image_base64": "...",
    "approval_status": "pending"
  }
}
```

Status update:
```json
{
  "type": "status_update",
  "detection_id": "uuid",
  "status": "completed",
  "result": { "confirmation_number": "123456" }
}
```

### `/ws/actions` (Server → CV Pipeline)

Approval action:
```json
{
  "type": "approval",
  "detection_id": "uuid",
  "action_type": "file_311",
  "detection_data": { "license_plate": "ABC123", "make_model": "Tesla Model 3" }
}
```

Completion acknowledgment (CV → Server):
```json
{
  "type": "action_complete",
  "detection_id": "uuid",
  "status": "completed"
}
```

## Database

Detections are stored in SQLite (`detections.db`) with fields: id, timestamp, track_id, vehicle_type, make_model, license_plate, location, thumbnail_path, approval_status, scene_description.

## Reconnection

The CV client (`app/cv_client.py`) uses exponential backoff (1s → 60s max) for WebSocket reconnection. The PWA reconnects automatically on disconnect.
