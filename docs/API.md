# Driveway Watcher REST API Documentation

Clean REST API for PWA and future native iOS app integration.

## Base URL

```
http://your-server:5000/api
```

## Authentication

Currently no authentication required. Future versions will support API keys.

## Endpoints

### System Status

#### GET /api/status

Returns pipeline status and basic system information.

**Response** `200 OK`:
```json
{
  "pipeline_running": true,
  "fps": 15.2,
  "uptime_seconds": 3600,
  "last_detection": "2025-11-08T14:30:00",
  "total_detections": 42
}
```

**Example Request:**
```bash
curl http://localhost:5000/api/status
```

---

### Detection History

#### GET /api/detections

Returns recent vehicle detection events.

**Query Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `limit` | integer | 20 | Maximum number of detections to return |
| `hours` | integer | 24 | Time window in hours to search |

**Response** `200 OK`:
```json
{
  "detections": [
    {
      "id": 1,
      "timestamp": "2025-11-08T14:30:00",
      "vehicle_type": "car",
      "make_model": "White Toyota Camry",
      "license_plate": "ABC123",
      "location": "driveway",
      "status": "parked"
    },
    {
      "id": 2,
      "timestamp": "2025-11-08T14:35:00",
      "vehicle_type": "truck",
      "make_model": "Ford F-150",
      "license_plate": "XYZ789",
      "location": "driveway",
      "status": "moving"
    }
  ],
  "total": 2,
  "limit": 20
}
```

**Example Requests:**
```bash
# Get last 10 detections from past 12 hours
curl "http://localhost:5000/api/detections?limit=10&hours=12"

# Get all detections from past 24 hours (up to limit)
curl "http://localhost:5000/api/detections"
```

**Detection Object Fields:**

| Field | Type | Description |
|-------|------|-------------|
| `id` | integer | Unique detection ID |
| `timestamp` | string (ISO 8601) | When detection occurred |
| `vehicle_type` | string | Type of vehicle (car, truck, motorcycle, etc.) |
| `make_model` | string | Vehicle make and model |
| `license_plate` | string | License plate text (if detected) |
| `location` | string | Where vehicle was detected |
| `status` | string | Vehicle status (detected, parked, moving) |

---

### Video Stream

#### GET /api/stream

Live MJPEG video stream with annotated frames.

**Response** `200 OK`:
```
Content-Type: multipart/x-mixed-replace; boundary=frame
```

**Example Usage:**
```html
<img src="http://localhost:5000/api/stream" alt="Live stream">
```

**Notes:**
- Streams continuously until client disconnects
- Each frame is annotated with bounding boxes and labels
- Quality: JPEG at 85% quality
- Frame rate depends on pipeline performance

---

#### GET /api/latest-frame

Returns a single frame (the most recent annotated frame).

**Response** `200 OK`:
```
Content-Type: image/jpeg
Cache-Control: no-cache, no-store, must-revalidate
```

**Response** `404 Not Found` (when no frame available):
```json
{
  "error": "No frame available"
}
```

**Response** `500 Internal Server Error` (encoding failed):
```json
{
  "error": "Failed to encode frame"
}
```

**Example Requests:**
```bash
# Download latest frame
curl http://localhost:5000/api/latest-frame -o frame.jpg

# Use in HTML
<img src="http://localhost:5000/api/latest-frame" alt="Latest frame">
```

**Use Cases:**
- Email/push notification attachments
- Periodic snapshots
- Mobile app thumbnail
- Debug/testing

---

### Settings

#### GET /api/settings

Retrieve current system settings.

**Response** `200 OK`:
```json
{
  "notifications_enabled": true,
  "sf311_enabled": false,
  "email_enabled": true,
  "polygon_points": [
    [100, 100],
    [200, 100],
    [200, 200],
    [100, 200]
  ]
}
```

**Settings Fields:**

| Field | Type | Description |
|-------|------|-------------|
| `notifications_enabled` | boolean | Enable/disable push notifications |
| `sf311_enabled` | boolean | Enable/disable SF311 automated reports |
| `email_enabled` | boolean | Enable/disable email alerts |
| `polygon_points` | array | Driveway polygon coordinates [[x,y], ...] |

---

#### POST /api/settings

Update system settings.

**Request Body:**
```json
{
  "notifications_enabled": false,
  "sf311_enabled": true,
  "email_enabled": true,
  "polygon_points": [[150, 150], [250, 150], [250, 250], [150, 250]]
}
```

**Notes:**
- All fields are optional - only included fields will be updated
- Polygon points must be valid coordinate arrays
- Changes take effect immediately

**Response** `200 OK`:
```json
{
  "success": true,
  "settings": {
    "notifications_enabled": false,
    "sf311_enabled": true,
    "email_enabled": true,
    "polygon_points": [[150, 150], [250, 150], [250, 250], [150, 250]]
  }
}
```

**Example Requests:**
```bash
# Disable SF311 reports
curl -X POST http://localhost:5000/api/settings \
  -H "Content-Type: application/json" \
  -d '{"sf311_enabled": false}'

# Update driveway polygon
curl -X POST http://localhost:5000/api/settings \
  -H "Content-Type: application/json" \
  -d '{"polygon_points": [[100,100], [200,100], [200,200], [100,200]]}'
```

---

## Legacy Endpoints

These endpoints are maintained for backward compatibility:

### GET /

Main web interface HTML page.

### GET /video_feed

MJPEG stream (same as `/api/stream`).

### GET /stats

Basic statistics (legacy format).

**Response:**
```json
{
  "fps": 15.2,
  "frames_served": 1234,
  "detections": 42,
  "last_update": 1699459200.0
}
```

---

## Error Responses

All API endpoints return standard HTTP status codes:

| Status Code | Meaning |
|-------------|---------|
| 200 | Success |
| 400 | Bad Request (invalid parameters) |
| 404 | Not Found (resource doesn't exist) |
| 500 | Internal Server Error |

**Error Response Format:**
```json
{
  "error": "Description of what went wrong"
}
```

---

## Rate Limiting

Currently no rate limiting implemented. Future versions will include:
- Per-IP rate limits
- API key quotas
- Burst protection

---

## CORS

CORS is not currently enabled. If accessing from a different origin:

```python
# Add to web_server.py
from flask_cors import CORS
CORS(app)
```

---

## WebSocket Support (Future)

Future versions will add WebSocket support for real-time updates:

```
ws://your-server:5000/ws/detections
```

**Example Message:**
```json
{
  "type": "detection",
  "data": {
    "id": 42,
    "timestamp": "2025-11-08T14:30:00",
    "vehicle_type": "car",
    "make_model": "Toyota Camry"
  }
}
```

---

## Client Examples

### Python

```python
import requests

# Get status
response = requests.get('http://localhost:5000/api/status')
status = response.json()
print(f"Pipeline running: {status['pipeline_running']}")

# Get recent detections
response = requests.get('http://localhost:5000/api/detections?limit=5')
detections = response.json()
for d in detections['detections']:
    print(f"{d['timestamp']}: {d['make_model']} ({d['license_plate']})")

# Update settings
requests.post('http://localhost:5000/api/settings', json={
    'sf311_enabled': False
})
```

### JavaScript/Fetch

```javascript
// Get status
fetch('http://localhost:5000/api/status')
  .then(res => res.json())
  .then(data => {
    console.log('FPS:', data.fps);
    console.log('Detections:', data.total_detections);
  });

// Get detections
fetch('http://localhost:5000/api/detections?limit=10')
  .then(res => res.json())
  .then(data => {
    data.detections.forEach(d => {
      console.log(`${d.timestamp}: ${d.make_model}`);
    });
  });

// Update settings
fetch('http://localhost:5000/api/settings', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ notifications_enabled: true })
})
  .then(res => res.json())
  .then(data => console.log('Settings updated:', data.settings));
```

### Swift (iOS)

```swift
import Foundation

// Get status
struct Status: Codable {
    let pipeline_running: Bool
    let fps: Double
    let uptime_seconds: Int
    let total_detections: Int
}

let url = URL(string: "http://localhost:5000/api/status")!
URLSession.shared.dataTask(with: url) { data, response, error in
    guard let data = data else { return }
    let status = try? JSONDecoder().decode(Status.self, from: data)
    print("FPS: \(status?.fps ?? 0)")
}.resume()

// Get detections
struct DetectionsResponse: Codable {
    let detections: [Detection]
    let total: Int
    let limit: Int
}

struct Detection: Codable {
    let id: Int
    let timestamp: String
    let vehicle_type: String
    let make_model: String
    let license_plate: String
}

let url2 = URL(string: "http://localhost:5000/api/detections?limit=10")!
URLSession.shared.dataTask(with: url2) { data, response, error in
    guard let data = data else { return }
    let result = try? JSONDecoder().decode(DetectionsResponse.self, from: data)
    result?.detections.forEach { detection in
        print("\(detection.timestamp): \(detection.make_model)")
    }
}.resume()
```

### cURL

```bash
# Get status
curl http://localhost:5000/api/status | jq

# Get recent detections
curl "http://localhost:5000/api/detections?limit=5" | jq

# Download latest frame
curl http://localhost:5000/api/latest-frame -o latest.jpg

# Update settings
curl -X POST http://localhost:5000/api/settings \
  -H "Content-Type: application/json" \
  -d '{"email_enabled": false}' | jq
```

---

## Integration with Detection Pipeline

To log detections from your pipeline, use the `add_detection()` helper:

```python
from web_server import add_detection

# When vehicle is detected
add_detection(
    vehicle_type="car",
    make_model="White Toyota Camry",
    license_plate="ABC123",
    location="driveway",
    status="parked"
)
```

This will:
1. Add to detection history (accessible via `/api/detections`)
2. Update total detection count
3. Make it available for notifications
4. Log to console

---

## Testing

### Test Suite

```bash
# Install pytest
pip install pytest requests

# Run tests (create test_api.py)
pytest test_api.py
```

### Manual Testing

```bash
# Health check
curl http://localhost:5000/api/status

# Test all endpoints
./test_api.sh
```

---

## Future Enhancements

Planned API improvements:

- [ ] Authentication with API keys
- [ ] WebSocket for real-time updates
- [ ] POST /api/detections (manual detection entry)
- [ ] DELETE /api/detections/:id
- [ ] GET /api/detections/:id (single detection)
- [ ] GET /api/stream/snapshot (high-quality snapshot)
- [ ] POST /api/polygon (update driveway polygon)
- [ ] GET /api/health (detailed health check)
- [ ] GET /api/logs (recent system logs)
- [ ] Rate limiting
- [ ] CORS support
- [ ] API versioning (/api/v1/...)

---

## Support

For API questions or issues:

1. Check this documentation
2. Review `/docs/PWA_SETUP.md`
3. Check server logs: `tail -f web_pipeline.log`
4. Test with cURL to isolate client vs server issues
