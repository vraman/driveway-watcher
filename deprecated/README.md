# Deprecated Code

These files are superseded by the active codebase but preserved for reference.

| File | What it was | Why it's here |
|------|-------------|---------------|
| `main.py` | Original single-frame prototype | Simple pipeline reference without GStreamer/web |
| `gstreamer_mps_pipeline.py` | Predecessor to `gstreamer_web_pipeline.py` | Has latency=200 config, FPS throttling, standalone mode |
| `camera.py` | OpenCV VideoCapture + mock image generator | Useful fallback if GStreamer is abandoned |
| `yolo.py` | Standalone YOLO detection (no tracking) | Simpler detection without ByteTrack |
| `form_fill.py` | Earlier SF311 Playwright automation | Manual review mode, different form interaction approach |
| `submit_311.py` | CLI wrapper for manual 311 filing | Standalone SF311 submission without the pipeline (see usage below) |
| `capture_pin_click.py` | SF311 form click coordinate calibration | Records where to click on the government form |
| `generate_pwa_icons.py` | Programmatic PWA icon generator (OpenCV) | Gradient backgrounds, car/camera icon, all PWA sizes |
| `download_weights.py` | Manual HuggingFace model weight download | Explicit model download (now auto-downloads in make_model.py) |
| `test_driveway_alert.py` | Manual test for detection API submission | Specific API payload and endpoint testing |
| `legacy_index.html` | Original web UI template | Old layout before the PWA rewrite |
| `WEB_UI_flask.md` | Flask-era install and usage guide | Superseded by FastAPI setup in README |

## Manual SF311 CLI usage (submit_311.py + form_fill.py)

Before the automated approval workflow existed, 311 reports were filed manually via CLI:

```bash
python submit_311.py \
  --address "123 Example St, San Francisco, CA" \
  --cross "Near 2nd Ave" \
  --neighborhood "Inner Sunset" \
  --image annotated_frame.jpg \
  --plate "8ABC123" \
  --vehicle "Toyota Camry (2018)" \
  --blocking-type "Driveway" \
  --name "Your Name" \
  --email "you@example.com"
```

Notes:
- Opens a visible browser and advances through the form using label-based locators. May pause on the review screen for manual confirmation.
- Some flows display a temporary password creation screen, handled automatically.
- If a field label changes on the SF311 form, adjust locators in `form_fill.py`.
