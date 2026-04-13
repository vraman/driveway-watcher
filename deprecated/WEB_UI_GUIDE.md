# Driveway Watcher - Web UI Guide

Real-time vehicle detection and scene analysis with a beautiful web interface.

## Overview

The web interface provides:
- 📹 **Live video stream** with real-time detection overlays
- 🎯 **Bounding boxes** on detected vehicles
- 🚗 **Vehicle make/model** classification labels
- 🔢 **License plate** recognition results
- 📝 **Scene descriptions** powered by Gemma 3
- 📊 **Live statistics** (FPS, frame count, uptime)

## Quick Start

### 1. Install Dependencies

```bash
# Install Python dependencies (includes Flask)
uv sync

# Or with pip
pip install -e .
```

### 2. Download Model Weights

```bash
# Download vehicle classification models (~3GB)
python download_weights.py
```

### 3. Run the Web Pipeline

```bash
# Start the web-enabled pipeline
python gstreamer_web_pipeline.py
```

This will:
- Start the GStreamer video processing pipeline
- Launch a Flask web server on port 5000
- Begin streaming annotated frames

### 4. Open Web Interface

Navigate to: **http://localhost:5000**

You should see:
- Live video feed with detection overlays
- Real-time statistics panel
- Color-coded bounding boxes and labels

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                  RTSP Camera Feed                            │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│  GStreamer Pipeline (Hardware Decode + Frame Queue)          │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│  YOLO Worker Thread                                          │
│  - Object Detection (YOLO v8)                               │
│  - Vehicle Processing (ThreadPoolExecutor)                  │
│    • License Plate Recognition (LPR)                        │
│    • Make/Model Classification                              │
│  - Scene Description (Gemma 3, every 5th frame)            │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│  Frame Annotator                                            │
│  - Draw bounding boxes (OpenCV)                             │
│  - Add text overlays                                        │
│  - Color-code results                                       │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│  Annotated Frame Queue (max 2 frames)                       │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│  Flask Web Server                                            │
│  - MJPEG Stream (/video_feed)                               │
│  - Stats API (/stats)                                       │
│  - Web UI (/)                                               │
└─────────────────────────────────────────────────────────────┘
                          ↓
┌─────────────────────────────────────────────────────────────┐
│  Web Browser (Your Screen!)                                 │
└─────────────────────────────────────────────────────────────┘
```

## Components

### 1. `app/frame_annotator.py`
Handles drawing detection results on frames:
- Bounding boxes with confidence scores
- Vehicle make/model labels (blue background)
- License plate text and boxes (yellow)
- Scene descriptions (gray, top of frame)
- Driveway zone polygon (green)

**Key Features:**
- Text with background rectangles for visibility
- Multi-line wrapping for long scene descriptions
- Color-coded overlays for different data types

### 2. `web_server.py`
Flask application serving the web interface:
- **`/`** - Main HTML interface
- **`/video_feed`** - MJPEG stream endpoint
- **`/stats`** - JSON statistics API

**Threading:**
- Runs in separate daemon thread
- Non-blocking frame generation from queue
- Automatic FPS calculation and stats tracking

### 3. `gstreamer_web_pipeline.py`
Extended GStreamer pipeline with web support:
- All features from `gstreamer_mps_pipeline.py`
- Frame annotation after detection
- Pushes annotated frames to web server queue
- Maintains non-blocking GStreamer callback

### 4. `templates/index.html`
Beautiful, responsive web interface:
- Live video display with status indicator
- Real-time statistics (FPS, frames, uptime)
- Feature list and overlay legend
- Gradient background with glassmorphism design
- Auto-updates stats every second

## Performance

### Frame Rate
- **Target:** 5 FPS (configurable via `TARGET_FPS`)
- **Web Stream:** Matches processing rate (~5-10 FPS)
- **Actual Rate:** Depends on hardware and model load

### Resource Usage
- **First Run:** High (model loading, ~180s timeout)
- **Steady State:** Moderate (60s timeout for inference)
- **Web Overhead:** Minimal (~5% CPU for Flask + MJPEG encoding)

### Optimization Tips

1. **Disable Scene Description** (major speedup):
   ```python
   ENABLE_SCENE_DESCRIPTION = False  # in gstreamer_web_pipeline.py
   ```

2. **Reduce Scene Description Frequency**:
   ```python
   SCENE_DESCRIPTION_INTERVAL = 10  # Every 10th frame instead of 5
   ```

3. **Lower Target FPS**:
   ```python
   TARGET_FPS = 3.0  # Process fewer frames per second
   ```

4. **Reduce Worker Count**:
   ```python
   MAX_OBJ_WORKERS = 2  # Fewer parallel vehicle processing threads
   ```

## Configuration

Edit these variables in `gstreamer_web_pipeline.py`:

```python
# Video source
RTSP_URL = "rtsp://REDACTED:REDACTED@your-camera-ip:554/stream1"

# Processing
TARGET_FPS = 5.0                    # Frame processing rate
MAX_OBJ_WORKERS = 4                 # Parallel vehicle processing
ENABLE_SCENE_DESCRIPTION = True     # Toggle Gemma scene analysis
SCENE_DESCRIPTION_INTERVAL = 5      # Run every Nth frame

# Timeouts
FIRST_RUN_TIMEOUT = 180.0          # Model loading (first frame)
NORMAL_RUN_TIMEOUT = 60.0          # Normal inference

# Web server
WEB_SERVER_PORT = 5000
WEB_SERVER_HOST = "0.0.0.0"        # 0.0.0.0 = all interfaces
```

## Troubleshooting

### Video stream not loading

**Check console for errors:**
```bash
python gstreamer_web_pipeline.py
# Look for: "[WebServer] Starting web server..."
```

**Verify pipeline is running:**
- Should see `[YOLO Worker] Processing frame...` messages
- Check for `[Scene] Description: ...` if scene desc enabled

**Browser console:**
- Open DevTools → Console
- Look for video stream errors
- Check `/stats` endpoint: http://localhost:5000/stats

### Low FPS / Lag

**Check timeouts:**
- Look for `⚠️ timeout` warnings in console
- Increase `NORMAL_RUN_TIMEOUT` if needed

**Reduce processing load:**
- Disable scene description
- Lower `TARGET_FPS`
- Reduce `MAX_OBJ_WORKERS`

### Connection refused

**Port already in use:**
```bash
# Change WEB_SERVER_PORT in gstreamer_web_pipeline.py
WEB_SERVER_PORT = 5001
```

**Firewall blocking:**
```bash
# On macOS, allow Python through firewall
# System Preferences → Security & Privacy → Firewall
```

## Accessing from Other Devices

### On Local Network

The server binds to `0.0.0.0` by default, making it accessible from other devices:

1. Find your computer's local IP:
   ```bash
   # macOS/Linux
   ifconfig | grep "inet "

   # Look for something like: 192.168.1.100
   ```

2. Access from another device:
   ```
   http://192.168.1.100:5000
   ```

### Secure Remote Access (Optional)

For remote access outside your network, use a tunnel service:

**Using ngrok:**
```bash
# Install ngrok: https://ngrok.com
ngrok http 5000

# Use the HTTPS URL provided (e.g., https://abc123.ngrok.io)
```

## Color Legend

Visual overlays use color coding:

| Color | Meaning |
|-------|---------|
| 🟢 Green boxes | Detected objects (YOLO) |
| 🟢 Green polygon | Driveway zone boundary |
| 🔵 Blue labels | Vehicle make/model |
| 🟡 Yellow boxes | License plates |
| 🟡 Yellow labels | Plate text + confidence |
| ⚫ Gray text | Scene description |

## API Endpoints

### GET `/`
Main web interface (HTML page)

### GET `/video_feed`
MJPEG video stream
- **Content-Type:** `multipart/x-mixed-replace; boundary=frame`
- **Usage:** Embedded in `<img>` tag

### GET `/stats`
JSON statistics
```json
{
  "fps": 5.2,
  "frames_served": 1234,
  "detections": 42,
  "last_update": 1699564823.456
}
```

## Development

### Adding Custom Overlays

Edit `app/frame_annotator.py`:

```python
def annotate_frame(self, frame, ...):
    # Your custom drawing logic here
    cv2.putText(frame, "Custom Text", (x, y), ...)
    return frame
```

### Modifying Web UI

Edit `templates/index.html`:
- Styles in `<style>` section
- JavaScript in `<script>` section
- Layout in `<body>` section

### Changing Stream Format

Currently uses MJPEG (simple, universal support).

To use WebSocket (lower latency):
1. Add `flask-socketio` dependency
2. Emit frames via Socket.IO
3. Update frontend to receive via WebSocket

## Known Limitations

1. **MJPEG Bandwidth:** Higher than H.264, but simpler to implement
2. **Browser Compatibility:** Works in all modern browsers
3. **Latency:** ~1-2 seconds due to processing + encoding
4. **Concurrent Viewers:** Each viewer gets independent stream (CPU scales linearly)

## Next Steps

- [ ] Add user authentication
- [ ] Implement frame recording/download
- [ ] Add detection event history
- [ ] Mobile-responsive improvements
- [ ] Dark/light theme toggle
- [ ] WebSocket streaming for lower latency
- [ ] Multi-camera support

## Credits

Built with:
- **Flask** - Web framework
- **GStreamer** - Video pipeline
- **OpenCV** - Image processing
- **YOLO v8** - Object detection
- **Gemma 3** - Scene understanding
- **Fast-ALPR** - License plate recognition

---

**Happy monitoring! 🚗📹**
