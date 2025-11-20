#!/usr/bin/env python3
"""
GStreamer pipeline with web streaming support.

Extends gstreamer_mps_pipeline.py to serve annotated frames to web interface.
"""

from typing import Any, List, Dict
import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst, GObject, GLib

import threading
import queue
import time
import numpy as np
from PIL import Image
import concurrent.futures
import os
import sys

from app.camera import get_camera_stream
from app.yolo import detect_objects
from app.tracker import track_objects, VehicleResultCache
from app.polygon import is_over_driveway, driveway_poly
from app.lpr import read_plate
from app.make_model import classify_vehicle
from app.scene import describe_scene_gemma
from app.frame_annotator import FrameAnnotator
from app.parking_detector import ParkingDetector
from app.dog_detector import DogDetector
from app.person_detector import PersonDetector
from app.email_notifier import EmailNotifier
from app.sf311_submitter import SF311Submitter
from app.cv_client import APIClient

# Import web server components
import web_server
from web_server import add_detection

# Initialize GStreamer
Gst.init(None)

# ------------- CONFIG -------------
RTSP_URL = "rtsp://REDACTED:REDACTED@your-camera-ip:554/stream1"
QUEUE_MAX = 2                 # tiny queue
TARGET_FPS = 15.0             # throttle to ~15 FPS for lower latency
DEVICE = "mps" if (hasattr(__import__("torch"), "backends") and __import__("torch").backends.mps.is_available()) else "cpu"
YOLO_WORKER_COUNT = 1         # YOLO inference threads (typically 1)
MAX_OBJ_WORKERS = 4           # parallel workers for per-object tasks (LPR + make/model)
ENABLE_SCENE_DESCRIPTION = True   # Gemma classifies parking status
SCENE_DESCRIPTION_INTERVAL = 5    # Run scene description every N frames
ENABLE_PARKING_DETECTION = True   # Enable parking detection with Gemma classification
DUMP_CROPS_DIR = "tmp_crops"
os.makedirs(DUMP_CROPS_DIR, exist_ok=True)

# Timeout configuration
FIRST_RUN_TIMEOUT = 180.0
NORMAL_RUN_TIMEOUT = 60.0
SCENE_DESC_CHECK_TIMEOUT = 10.0

# Web server configuration
WEB_SERVER_PORT = 8000
WEB_SERVER_HOST = "0.0.0.0"

# Tracking configuration
ENABLE_TRACKING = True            # Use object tracking for persistent IDs
CACHE_EXPIRY_SECONDS = 30.0       # How long to keep cached vehicle results
# ----------------------------------

# Frame queue between GStreamer and YOLO worker
frame_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=QUEUE_MAX)
terminate = threading.Event()

# Initialize frame annotator
annotator = FrameAnnotator()

# ---- LPR wrapper function ----
def read_plate_crop(pil_image: Image.Image) -> List[Dict[str, Any]]:
    """Run LPR on PIL image crop and return list of plate results (dicts)."""
    import tempfile

    with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False, dir=DUMP_CROPS_DIR) as tmp_file:
        tmp_path = tmp_file.name
        pil_image.save(tmp_path, 'JPEG')

    try:
        alpr_results = read_plate(tmp_path)
        results = []
        for result in alpr_results:
            lpbbox = result.detection.bounding_box
            results.append({
                'text': result.ocr.text,
                'confidence': result.ocr.confidence,
                'bbox': (int(lpbbox.x1), int(lpbbox.y1), int(lpbbox.x2), int(lpbbox.y2))
            })
        return results
    finally:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ---- GStreamer appsink callback ----
def on_new_sample(sink, data=None):
    """Pull sample, copy buffer to numpy, put to frame_queue."""
    sample = sink.emit("pull-sample")
    if sample is None:
        return Gst.FlowReturn.OK

    buf = sample.get_buffer()
    caps = sample.get_caps()
    s = caps.get_structure(0)
    w = s.get_value("width")
    h = s.get_value("height")

    result, mapinfo = buf.map(Gst.MapFlags.READ)
    if not result:
        return Gst.FlowReturn.OK

    try:
        arr = np.frombuffer(mapinfo.data, dtype=np.uint8)
        expected = w * h * 3
        if arr.size < expected:
            return Gst.FlowReturn.OK
        frame = arr.reshape((h, w, 3)).copy()
    finally:
        buf.unmap(mapinfo)

    # best-effort push: drop oldest if full
    try:
        frame_queue.put_nowait(frame)
    except queue.Full:
        try:
            _ = frame_queue.get_nowait()
            frame_queue.put_nowait(frame)
        except queue.Empty:
            pass

    return Gst.FlowReturn.OK


# ---- YOLO worker thread ----
def yolo_worker():
    """Process frames, run detection, and push annotated frames to web server."""
    last_ts = 0.0
    interval = 1.0 / TARGET_FPS if TARGET_FPS > 0 else 0.0

    obj_executor = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_OBJ_WORKERS)

    frame_count = 0
    first_run = True
    scene_description = None  # Cache scene description across frames

    # Initialize vehicle result cache for tracking
    vehicle_cache = VehicleResultCache(expiry_seconds=CACHE_EXPIRY_SECONDS)

    # Initialize API client for real-time approval workflow
    api_backend_url = os.getenv('API_BACKEND_URL', 'http://localhost:8000')
    approval_required = os.getenv('APPROVAL_REQUIRED', 'true').lower() == 'true'

    # Track which detections have been submitted to API
    submitted_detections = {}  # track_id -> detection_id

    api_client = None
    if approval_required:
        api_client = APIClient(api_url=api_backend_url)
        api_client.start_websocket()
        print(f"[API Client] Connected to {api_backend_url}, approval workflow enabled")

    # Initialize email notifier (reads config from environment)
    email_notifier = EmailNotifier(
        cooldown_seconds=300.0  # 5 minutes between emails for same vehicle
    )

    # Initialize SF311 submitter (reads config from environment)
    sf311_enabled = os.getenv('SF311_ENABLED', 'false').lower() == 'true'
    sf311_submitter = None
    if sf311_enabled:
        sf311_submitter = SF311Submitter(
            address=os.getenv('SF311_ADDRESS', ''),
            cross_street=os.getenv('SF311_CROSS_STREET'),
            neighborhood=os.getenv('SF311_NEIGHBORHOOD'),
            contact_name=os.getenv('SF311_CONTACT_NAME'),
            contact_email=os.getenv('SF311_CONTACT_EMAIL'),
            contact_phone=os.getenv('SF311_CONTACT_PHONE'),
            cooldown_seconds=300.0,  # 5 minutes between reports for same vehicle
            headless=os.getenv('SF311_HEADLESS', 'true').lower() == 'true',
        )

    # Set up approval callback for API client
    def handle_approval(approval_data: dict):
        """Called when user approves a detection via PWA."""
        detection_id = approval_data.get('detection_id')
        action_type = approval_data.get('action_type')
        detection = approval_data.get('detection', {})

        print(f"[Approval] Received approval for {detection_id}, action: {action_type}")

        if action_type == 'file_311' and sf311_submitter:
            # Extract detection info
            vehicle_make_model = detection.get('vehicle_make_model', 'Unknown vehicle')
            license_plate = detection.get('license_plate', 'Unknown plate')
            scene_desc = detection.get('scene_description', '')

            # Use raw_image_base64 for SF311 filing (no annotations)
            # Falls back to image_base64 if raw not available
            image_base64 = detection.get('raw_image_base64') or detection.get('image_base64')

            print(f"[SF311] Filing report for {vehicle_make_model} ({license_plate})")
            if detection.get('raw_image_base64'):
                print(f"[SF311] Using raw frame (no annotations) for filing")
            else:
                print(f"[SF311] Using annotated frame (raw not available)")

            # File SF311 report with raw image
            success, result = sf311_submitter.file_report(
                vehicle_description=vehicle_make_model,
                license_plate=license_plate,
                additional_details=scene_desc,
                image_base64=image_base64
            )

            if success:
                print(f"[SF311] ✅ Report filed successfully: {result}")
                if api_client:
                    api_client.report_action_complete(detection_id, result)
            else:
                print(f"[SF311] ❌ Failed to file report: {result}")
                if api_client:
                    api_client.report_action_failed(detection_id, str(result))
        else:
            print(f"[Approval] Action {action_type} not configured")

    if api_client:
        api_client.set_approval_callback(handle_approval)

    # Initialize parking detector
    parking_detector = ParkingDetector(
        motion_threshold=100.0,        # pixels^2 variance (higher = stricter)
        speed_threshold=20.0,          # pixels/second (higher = stricter)
        stationary_duration=3.0,       # seconds to confirm parking
        min_tracking_duration=2.0,     # minimum tracking before checking
        gemma_weight=0.4,              # 40% weight for Gemma's classification
        hysteresis_factor=2.0,         # 2x thresholds required to unpark
        email_notifier=email_notifier,  # Pass email notifier for driveway alerts
        sf311_submitter=sf311_submitter,  # Pass SF311 submitter for automated reporting
        detection_callback=add_detection  # Track detections for web UI history
    ) if ENABLE_PARKING_DETECTION else None

    # Initialize dog detector
    dog_detector = DogDetector(
        motion_threshold=50.0,         # pixels^2 variance (lower for dogs)
        speed_threshold=5.0,           # pixels/second (lower for dogs)
        stationary_duration=2.0,       # seconds to confirm stopped
        min_tracking_duration=1.0,     # minimum tracking before checking
        email_notifier=email_notifier,  # Pass email notifier for alerts
        detection_callback=add_detection  # Track detections for web UI history
    )

    # Initialize person detector
    person_detector = PersonDetector(
        detection_callback=add_detection,  # Track detections for web UI history
        email_notifier=email_notifier  # Pass email notifier for alerts
    )

    while not terminate.is_set():
        try:
            frame = frame_queue.get(timeout=0.5)
        except queue.Empty:
            continue

        now = time.time()
        if interval > 0 and (now - last_ts) < interval:
            continue
        last_ts = now

        # Run YOLO detection/tracking (all classes in one call to avoid tracker confusion)
        print(f"[YOLO Worker] Processing frame {frame.shape}")
        if ENABLE_TRACKING:
            # Track all classes in one call: person=0, car=2, motorcycle=3, bus=5, truck=7, dog=16
            all_detections = track_objects(frame, persist=True, classes=[0, 2, 3, 5, 7, 16])

            # Split detections by class
            vehicle_detections = [d for d in all_detections if d.get('cls_id') in [2, 3, 5, 7]]
            dog_detections = [d for d in all_detections if d.get('cls_id') == 16]
            person_detections = [d for d in all_detections if d.get('cls_id') == 0]

            print(f"[YOLO Worker] Found {len(vehicle_detections)} vehicle tracks, {len(dog_detections)} dog tracks, {len(person_detections)} person tracks")
        else:
            all_detections = detect_objects(frame)
            vehicle_detections = [d for d in all_detections if d.get("cls_name") in ("car","truck","bus","motorbike")]
            dog_detections = [d for d in all_detections if d.get("cls_name") == "dog"]
            person_detections = [d for d in all_detections if d.get("cls_name") == "person"]
            print(f"[YOLO Worker] Found {len(vehicle_detections)} vehicles, {len(dog_detections)} dogs, {len(person_detections)} people")

        detections = vehicle_detections  # For backward compatibility with existing code

        # Process dog detections
        if dog_detector and dog_detections:
            dog_detector.update(dog_detections, frame=frame)

        # Process person detections
        if person_detector and person_detections:
            person_detector.update(person_detections, frame=frame)

        # Scene description with parking classification (optional)
        scene_future = None
        if ENABLE_SCENE_DESCRIPTION and (frame_count % SCENE_DESCRIPTION_INTERVAL == 0):
            if vehicle_detections:
                # Build prompt for Gemma to classify parking status
                vehicle_info = []
                for i, obj in enumerate(vehicle_detections):
                    cls_name = obj['cls_name']
                    track_id = obj.get('track_id', 'unknown')
                    bbox = obj['bbox']
                    x1, y1, x2, y2 = map(int, bbox)

                    # Get current state from parking detector
                    current_state = 'MOVING'  # default
                    if parking_detector and track_id in parking_detector.tracks:
                        current_state = parking_detector.tracks[track_id].state

                    vehicle_info.append(f"Vehicle #{track_id} ({cls_name}) at [{x1},{y1},{x2},{y2}] - motion analysis suggests: {current_state}")

                scene_prompt = (
                    "Analyze this image and verify/correct each vehicle's parking status.\n\n"
                    "Detected vehicles with motion-based state estimates:\n" +
                    "\n".join(vehicle_info) + "\n\n"
                    "For each vehicle, based on what you SEE in the image:\n"
                    "- If the motion analysis is correct, keep the same state\n"
                    "- If you see visual evidence that contradicts it, change the state\n\n"
                    "States:\n"
                    "- PARKED: Completely stationary, positioned in a parking spot or driveway\n"
                    "- PARKING: In the process of parking (slowing down, maneuvering into position)\n"
                    "- MOVING: In motion, driving, or traveling\n\n"
                    "Only change the state if you have clear visual evidence. When in doubt, keep the motion analysis state.\n\n"
                    "Respond in this exact format:\n"
                    "Vehicle #<id>: PARKED/PARKING/MOVING (brief reason for keeping or changing state)\n"
                    "Scene: <overall scene description>"
                )
            else:
                scene_prompt = "Describe the scene. Are there any parked vehicles visible?"

            scene_future = obj_executor.submit(describe_scene_gemma, frame, scene_prompt)

        frame_count += 1

        # Cleanup expired cache entries periodically
        if frame_count % 100 == 0:
            vehicle_cache.cleanup_expired()

        # Process each vehicle
        futures = []
        vehicle_results = []
        track_id_to_index = {}  # Map track_id -> result index for updating cache

        for i, det in enumerate(vehicle_detections):
            x1, y1, x2, y2 = map(int, det["bbox"])
            track_id = det.get("track_id")

            # Check if we have cached results for this track ID
            if ENABLE_TRACKING and track_id is not None:
                cached_result = vehicle_cache.get(track_id)
                if cached_result is not None:
                    # Use cached results
                    print(f"[Vehicle {i}] Using cached results for track_id={track_id}")
                    vehicle_results.append({
                        "index": i,
                        "bbox": (x1, y1, x2, y2),
                        "detection": det,
                        "make_model": cached_result.get("make_model", "unknown"),
                        "lpr": cached_result.get("lpr", [])
                    })
                    continue

            # Need to process this vehicle
            print(f"[Vehicle {i}] No cached results for track_id={track_id}, will process")
            crop_bgr = frame[y1:y2, x1:x2].copy()
            crop_rgb = crop_bgr[..., ::-1]
            pil_crop = Image.fromarray(crop_rgb)

            futures.append(obj_executor.submit(process_vehicle_object, i, det, pil_crop, (x1,y1,x2,y2), first_run))
            if track_id is not None:
                track_id_to_index[track_id] = i

        # Gather results
        timeout = FIRST_RUN_TIMEOUT if first_run else NORMAL_RUN_TIMEOUT
        gather_start = time.time()
        completed_count = 0

        try:
            for fut in concurrent.futures.as_completed(futures, timeout=timeout):
                try:
                    res = fut.result(timeout=1.0)
                    completed_count += 1
                    vehicle_results.append(res)

                    # Cache results for tracked vehicles
                    if ENABLE_TRACKING:
                        det = res.get("detection", {})
                        track_id = det.get("track_id")
                        if track_id is not None:
                            vehicle_cache.set(track_id, {
                                "make_model": res.get("make_model", "unknown"),
                                "lpr": res.get("lpr", [])
                            })
                            print(f"[Cache] Stored results for track_id={track_id}")

                except concurrent.futures.TimeoutError:
                    gather_time = time.time() - gather_start
                    print(f"[YOLO Worker] Individual future timeout after {gather_time:.2f}s")
                    continue
                except Exception as e:
                    print(f"[YOLO Worker] object processing error: {e}")
        except concurrent.futures.TimeoutError:
            gather_time = time.time() - gather_start
            print(f"[YOLO Worker] ⚠️  Overall timeout after {gather_time:.2f}s - {completed_count}/{len(futures)} vehicles processed")

        gather_time = time.time() - gather_start
        if completed_count < len(futures):
            print(f"[YOLO Worker] Completed {completed_count}/{len(futures)} futures in {gather_time:.2f}s")
        else:
            print(f"[YOLO Worker] All {completed_count} futures completed in {gather_time:.2f}s")
            if first_run:
                first_run = False
                print("[YOLO Worker] ✅ Models loaded, switching to faster timeouts")

        # Get scene description if available (updates cached description)
        if scene_future is not None:
            try:
                new_description = scene_future.result(timeout=SCENE_DESC_CHECK_TIMEOUT)
                if new_description:
                    scene_description = new_description  # Update cache
                    print(f"[Scene] Description updated: {scene_description[:100]}...")
            except concurrent.futures.TimeoutError:
                print(f"[Scene] Description still processing (non-blocking, using cached)")
            except Exception as e:
                print(f"[Scene] Description error: {e}")

        # Update parking detector
        parking_status = None
        if parking_detector is not None:
            parking_status = parking_detector.update(detections, scene_description, frame, vehicle_results)

        # Annotate frame with all detection results (BEFORE submission)
        # Combine vehicle, dog, and person detections for annotation
        all_detections = detections + dog_detections + person_detections
        annotated_frame = annotator.annotate_frame(
            frame=frame,
            detections=all_detections,
            vehicle_results=vehicle_results,
            scene_description=scene_description,
            driveway_poly=driveway_poly,
            parking_status=parking_status
        )

        # Submit newly parked vehicles to API with annotated frame
        if parking_detector is not None and parking_status and parking_status['newly_parked']:
            for event in parking_status['newly_parked']:
                track_id = event['track_id']
                bbox = event.get('bbox')

                # Check if vehicle is over driveway - only submit approvals for driveway violations
                if bbox is None:
                    continue

                over_driveway = is_over_driveway(bbox)
                if not over_driveway:
                    print(f"[Parking] Vehicle #{track_id} parked on street - skipping approval")
                    continue

                print(f"[Parking] 🅿️  NEW: Vehicle #{track_id} parked in DRIVEWAY - submitting for approval")

                # Submit to API backend for approval workflow
                if api_client and track_id not in submitted_detections:
                    # Get vehicle details
                    vehicle_result = next((vr for vr in vehicle_results if vr.get('detection', {}).get('track_id') == track_id), None)
                    make_model = vehicle_result.get('make_model', 'Unknown vehicle') if vehicle_result else 'Unknown vehicle'

                    # Get license plate
                    license_plate = None
                    if vehicle_result and vehicle_result.get('lpr'):
                        plates = vehicle_result['lpr']
                        if plates:
                            license_plate = plates[0].get('text', 'Unknown')

                    # Get bounding box
                    bbox_dict = None
                    if 'bbox' in event:
                        x1, y1, x2, y2 = event['bbox']
                        bbox_dict = {'x1': int(x1), 'y1': int(y1), 'x2': int(x2), 'y2': int(y2)}

                    # Submit detection with BOTH annotated and raw frames
                    from datetime import datetime
                    detection_id = api_client.submit_detection(
                        frame=annotated_frame,  # Annotated frame for approval UI
                        raw_frame=frame,  # Raw frame for SF311 filing
                        vehicle_make_model=make_model,
                        license_plate=license_plate,
                        scene_description=scene_description,
                        bounding_box=bbox_dict,
                        timestamp=datetime.utcnow().isoformat()
                    )

                    if detection_id:
                        submitted_detections[track_id] = detection_id
                        print(f"[API] ✅ Submitted detection {detection_id} for vehicle #{track_id}")
                    else:
                        print(f"[API] ❌ Failed to submit detection for vehicle #{track_id}")

        # Push annotated frame to web server queue
        try:
            web_server.annotated_frame_queue.put_nowait(annotated_frame)
        except queue.Full:
            try:
                _ = web_server.annotated_frame_queue.get_nowait()
                web_server.annotated_frame_queue.put_nowait(annotated_frame)
            except queue.Empty:
                pass

    obj_executor.shutdown(wait=True)


# ---- per-object processing function ----
def process_vehicle_object(idx: int, det: Dict[str,Any], pil_crop: Image.Image, bbox, is_first_run: bool = False):
    """Run LPR and make/model classifier on vehicle crop."""
    start_time = time.time()
    x1,y1,x2,y2 = bbox
    track_id = det.get('track_id', 'unknown')

    print(f"[Object {idx}] Starting processing for track_id={track_id}, first_run={is_first_run}")

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        lpr_start = time.time()
        f_lpr = ex.submit(read_plate_crop, pil_crop)
        print(f"[Object {idx}] LPR task submitted")
        mm_start = time.time()
        f_mm  = ex.submit(classify_vehicle, pil_crop)
        print(f"[Object {idx}] Make/model task submitted")

        lpr_results = []
        mm_label = None

        lpr_timeout = FIRST_RUN_TIMEOUT if is_first_run else NORMAL_RUN_TIMEOUT
        mm_timeout = FIRST_RUN_TIMEOUT if is_first_run else NORMAL_RUN_TIMEOUT

        print(f"[Object {idx}] Waiting for LPR (timeout={lpr_timeout:.0f}s)...")
        try:
            lpr_results = f_lpr.result(timeout=lpr_timeout)
            lpr_elapsed = time.time() - lpr_start
            print(f"[Object {idx}] LPR completed in {lpr_elapsed:.2f}s")
        except concurrent.futures.TimeoutError:
            lpr_elapsed = time.time() - lpr_start
            print(f"[Object {idx}] ⚠️  LPR timeout after {lpr_elapsed:.2f}s (track_id={track_id})")
            lpr_results = []
        except Exception as e:
            print(f"[Object {idx}] LPR error: {e}")
            lpr_results = []

        print(f"[Object {idx}] Waiting for make/model (timeout={mm_timeout:.0f}s)...")
        try:
            mm_label = f_mm.result(timeout=mm_timeout)
            mm_elapsed = time.time() - mm_start
            print(f"[Object {idx}] Make/model completed in {mm_elapsed:.2f}s")
        except concurrent.futures.TimeoutError:
            mm_elapsed = time.time() - mm_start
            print(f"[Object {idx}] ⚠️  Make/model timeout after {mm_elapsed:.2f}s (track_id={track_id})")
            mm_label = "unknown"
        except Exception as e:
            print(f"[Object {idx}] Make/model error: {e}")
            mm_label = "unknown"

    total_elapsed = time.time() - start_time
    print(f"[Object {idx}] Total processing time: {total_elapsed:.2f}s")

    return {
        "index": idx,
        "bbox": bbox,
        "detection": det,
        "make_model": mm_label,
        "lpr": lpr_results
    }


# ---- Pipeline builder ----
def build_pipeline(rtsp_url: str) -> Gst.Pipeline:
    """Build GStreamer pipeline with hardware decode support."""
    hw_decode_elem = "vtdec_hw"
    pipeline_template = (
        'rtspsrc location={url} latency=200 ! '
        'rtph264depay ! h264parse ! {decoder} ! '
        'videoconvert ! video/x-raw,format=BGR ! '
        'appsink name=appsink emit-signals=true max-buffers=1 drop=true'
    )

    pipeline_str = pipeline_template.format(url=rtsp_url, decoder=hw_decode_elem)
    try:
        pipeline = Gst.parse_launch(pipeline_str)
        if not pipeline.get_by_name("appsink"):
            raise RuntimeError("appsink not in pipeline")
        print("Using hardware decode pipeline:", pipeline_str)
        return pipeline
    except Exception as e:
        print(f"Hardware decode failed ({e}), falling back to software decode...")
        pipeline_str = pipeline_template.format(url=rtsp_url, decoder="avdec_h264")
        pipeline = Gst.parse_launch(pipeline_str)
        print("Using software decode pipeline:", pipeline_str)
        return pipeline


# ---- main / startup ----
def main():
    # Start web server in separate thread
    web_thread = threading.Thread(
        target=web_server.run_server,
        kwargs={"host": WEB_SERVER_HOST, "port": WEB_SERVER_PORT, "debug": False},
        daemon=True
    )
    web_thread.start()
    print(f"[Main] Web server started on http://{WEB_SERVER_HOST}:{WEB_SERVER_PORT}")

    # Build and start GStreamer pipeline
    pipeline = build_pipeline(RTSP_URL)
    appsink = pipeline.get_by_name("appsink")
    if appsink is None:
        print("appsink not found, aborting")
        return

    appsink.connect("new-sample", on_new_sample)

    # Start YOLO worker thread
    yolo_t = threading.Thread(target=yolo_worker, daemon=True)
    yolo_t.start()

    # Start pipeline
    ret = pipeline.set_state(Gst.State.PLAYING)
    if ret == Gst.StateChangeReturn.FAILURE:
        print("ERROR: Failed to start pipeline")
        return
    elif ret == Gst.StateChangeReturn.ASYNC:
        print("Pipeline state change is async, waiting...")
        ret = pipeline.get_state(Gst.CLOCK_TIME_NONE)
        if ret[0] == Gst.StateChangeReturn.FAILURE:
            print("ERROR: Pipeline failed to start")
            return

    print("=" * 70)
    print("🚀 DRIVEWAY VISION WEB INTERFACE READY")
    print("=" * 70)
    print(f"📹 Pipeline: PLAYING")
    print(f"🌐 Web UI: http://localhost:{WEB_SERVER_PORT}")
    print(f"⌨️  Press Ctrl-C to stop")
    print("=" * 70)

    # Use GLib MainLoop
    loop = GLib.MainLoop()
    try:
        loop.run()
    except KeyboardInterrupt:
        print("\n[Main] Interrupted, shutting down...")
    finally:
        terminate.set()
        pipeline.set_state(Gst.State.NULL)
        print("[Main] Pipeline stopped.")


if __name__ == "__main__":
    main()
