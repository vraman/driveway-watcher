#!/usr/bin/env python3
"""
gstreamer_mps_pipeline.py

Minimal GStreamer -> OpenCV -> MPS inference pipeline with:
 - hardware decode on mac (VideoToolbox) if available
 - appsink drop + max-buffers=1
 - best-effort throttling to TARGET_FPS
 - asynchronous YOLO detection
 - per-object parallel processing (make/model + LPR) with limited workers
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
from app.polygon import is_over_driveway, driveway_poly
from app.lpr import read_plate
from app.make_model import classify_vehicle  
from app.scene import describe_scene_blip, describe_scene_gemma

# Initialize GStreamer
Gst.init(None)

# ------------- CONFIG -------------
RTSP_URL = "rtsp://REDACTED:REDACTED@your-camera-ip:554/stream1"
QUEUE_MAX = 2                 # tiny queue
TARGET_FPS = 5.0              # throttle to ~5 FPS
DEVICE = "mps" if (hasattr(__import__("torch"), "backends") and __import__("torch").backends.mps.is_available()) else "cpu"
YOLO_WORKER_COUNT = 1         # YOLO inference threads (typically 1)
MAX_OBJ_WORKERS = 4           # parallel workers for per-object tasks (LPR + make/model) - increased for better parallelism
ENABLE_SCENE_DESCRIPTION = True  # Set to False to disable scene description (major speedup)
SCENE_DESCRIPTION_INTERVAL = 5  # Run scene description every N frames (1 = every frame, 5 = every 5th frame)
DUMP_CROPS_DIR = "tmp_crops"  # optional: where LPR expects file path; create if needed
os.makedirs(DUMP_CROPS_DIR, exist_ok=True)

# Timeout configuration
FIRST_RUN_TIMEOUT = 180.0  # Longer timeout for first-time model loading (3GB+ models can be slow)
NORMAL_RUN_TIMEOUT = 60.0  # Timeout for normal inference (ensemble + LPR can be slow, especially on CPU)
SCENE_DESC_CHECK_TIMEOUT = 10.0  # Timeout for checking if scene description is ready
# ----------------------------------

# Frame queue between GStreamer and YOLO worker
frame_queue: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=QUEUE_MAX)
terminate = threading.Event()

# ---- LPR wrapper function ----
def read_plate_crop(pil_image: Image.Image) -> List[Dict[str, Any]]:
    """
    Run LPR on PIL image crop and return list of plate results (dicts).
    Saves PIL image to temp file, calls read_plate, then converts results to dict format.
    """
    import tempfile
    import os
    
    # Save PIL image to temporary file
    with tempfile.NamedTemporaryFile(suffix='.jpg', delete=False, dir=DUMP_CROPS_DIR) as tmp_file:
        tmp_path = tmp_file.name
        pil_image.save(tmp_path, 'JPEG')
    
    try:
        # Call the actual read_plate function
        alpr_results = read_plate(tmp_path)
        
        # Convert ALPR result objects to dict format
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
        # Clean up temp file
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

# ---- GStreamer appsink callback (very fast) ----
def on_new_sample(sink, data=None):
    """
    Called in GStreamer streaming thread. Keep very small and non-blocking.
    Pull sample, copy buffer to numpy, put to frame_queue (drop oldest if full).
    """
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
        # appsink configured to give BGR byte-packed pixels
        arr = np.frombuffer(mapinfo.data, dtype=np.uint8)
        # defensive: if size does not match, bail quickly
        expected = w * h * 3
        if arr.size < expected:
            # truncated buffer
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
    """
    Pull frames from frame_queue, throttle to TARGET_FPS, run YOLO asynchronously,
    then submit per-object jobs to object executor (ThreadPool).
    """
    last_ts = 0.0
    interval = 1.0 / TARGET_FPS if TARGET_FPS > 0 else 0.0

    # ThreadPool for per-object processing (LPR + make/model)
    obj_executor = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_OBJ_WORKERS)
    
    frame_count = 0  # Track frames for scene description interval
    first_run = True  # Track if this is the first run (models need to load)

    while not terminate.is_set():
        try:
            frame = frame_queue.get(timeout=0.5)  # BGR numpy
        except queue.Empty:
            continue

        now = time.time()
        if interval > 0 and (now - last_ts) < interval:
            # skip this frame if we are running too fast (drop it)
            continue
        last_ts = now

        # run YOLO (inference can be heavy; do it here so streaming thread is light)
        # detect_objects expects BGR numpy (matching our appsink)
        print(f"[YOLO Worker] Processing frame {frame.shape}")
        detections = detect_objects(frame)
        print(f"[YOLO Worker] Found {len(detections)} detections")

        # filter vehicles and intersection with driveway might happen here
        vehicle_detections = [d for d in detections if d.get("cls_name") in ("car","truck","bus","motorbike")]

        # Scene description (optional, can be slow)
        scene_future = None
        if ENABLE_SCENE_DESCRIPTION and (frame_count % SCENE_DESCRIPTION_INTERVAL == 0):
            # Create YOLO summary for scene description prompt
            yolo_summary = []
            for obj in detections:
                cls_name = obj['cls_name']
                bbox = obj['bbox']
                x1, y1, x2, y2 = map(int, bbox)
                yolo_summary.append(f"{cls_name} at [{x1},{y1},{x2},{y2}]")
            
            # Create prompt for scene description
            if yolo_summary:
                scene_prompt = (
                    "You are a scene description assistant. "
                    "Pay attention to vehicles, people, and environment. "
                    "Here are the detected objects:\n" +
                    "\n".join(yolo_summary) +
                    "\nDescribe the scene based on these objects in a clear and structured manner."
                )
            else:
                scene_prompt = "Describe the scene in the image. There are no detected objects."

            # Run scene description in parallel (non-blocking)
            scene_future = obj_executor.submit(describe_scene_gemma, frame, scene_prompt)
        
        frame_count += 1

        # For each detected vehicle, create a future that runs LPR and make/model in parallel
        futures = []
        for i, det in enumerate(vehicle_detections):
            x1, y1, x2, y2 = map(int, det["bbox"])
            # crop BGR region
            crop_bgr = frame[y1:y2, x1:x2].copy()  # keep local copy
            # convert to PIL for models expecting PIL
            crop_rgb = crop_bgr[..., ::-1]
            pil_crop = Image.fromarray(crop_rgb)

            # submit a function that handles both LPR and make/model in parallel per object
            futures.append(obj_executor.submit(process_vehicle_object, i, det, pil_crop, (x1,y1,x2,y2), first_run))

        # optional: gather results (non-blocking)
        # Use longer timeout for first run (model loading), shorter after
        timeout = FIRST_RUN_TIMEOUT if first_run else NORMAL_RUN_TIMEOUT
        gather_start = time.time()
        completed_count = 0

        try:
            for fut in concurrent.futures.as_completed(futures, timeout=timeout):
                try:
                    res = fut.result(timeout=1.0)  # Quick timeout for already-completed futures
                    completed_count += 1
                    # handle res: e.g., annotate, save, fill form, etc.
                    handle_vehicle_result(res)
                except concurrent.futures.TimeoutError:
                    gather_time = time.time() - gather_start
                    print(f"[YOLO Worker] Individual future timeout after {gather_time:.2f}s")
                    continue
                except Exception as e:
                    print(f"[YOLO Worker] object processing error: {e}")
        except concurrent.futures.TimeoutError:
            # Overall timeout - some futures didn't complete in time
            gather_time = time.time() - gather_start
            print(f"[YOLO Worker] ⚠️  Overall timeout after {gather_time:.2f}s - {completed_count}/{len(futures)} vehicles processed")
            print(f"[YOLO Worker] {'First run' if first_run else 'Normal run'} - models may still be loading, will retry next frame")

        gather_time = time.time() - gather_start
        if completed_count < len(futures):
            print(f"[YOLO Worker] Completed {completed_count}/{len(futures)} futures in {gather_time:.2f}s")
        else:
            print(f"[YOLO Worker] All {completed_count} futures completed in {gather_time:.2f}s")
            # If all futures completed, mark first_run as False (models are loaded)
            if first_run:
                first_run = False
                print("[YOLO Worker] ✅ Models loaded, switching to faster timeouts")
        
        # Get scene description result (non-blocking, don't wait if it's slow)
        if scene_future is not None:
            try:
                scene_description = scene_future.result(timeout=SCENE_DESC_CHECK_TIMEOUT)  # Check with reasonable timeout
                print(f"[Scene] Description: {scene_description}")
            except concurrent.futures.TimeoutError:
                # Scene description still running, that's OK - continue to next frame
                print(f"[Scene] Description still processing (non-blocking, checked after {SCENE_DESC_CHECK_TIMEOUT}s)")
            except Exception as e:
                print(f"[Scene] Description error: {e}")

    obj_executor.shutdown(wait=True)

# ---- per-object processing function ----
def process_vehicle_object(idx: int, det: Dict[str,Any], pil_crop: Image.Image, bbox, is_first_run: bool = False):
    """
    Runs in object thread pool. Does:
      - run LPR on crop
      - run make/model classifier
    returns aggregated result dict
    """
    start_time = time.time()
    x1,y1,x2,y2 = bbox

    # run LPR and make/model in parallel if possible using nested executor (small)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        lpr_start = time.time()
        f_lpr = ex.submit(read_plate_crop, pil_crop)
        mm_start = time.time()
        f_mm  = ex.submit(classify_vehicle, pil_crop)

        lpr_results = []
        mm_label = None

        # Use appropriate timeout based on first run
        lpr_timeout = FIRST_RUN_TIMEOUT if is_first_run else NORMAL_RUN_TIMEOUT
        mm_timeout = FIRST_RUN_TIMEOUT if is_first_run else NORMAL_RUN_TIMEOUT

        try:
            lpr_results = f_lpr.result(timeout=lpr_timeout)
            lpr_elapsed = time.time() - lpr_start
            print(f"[Object {idx}] LPR completed in {lpr_elapsed:.2f}s")
        except concurrent.futures.TimeoutError:
            lpr_elapsed = time.time() - lpr_start
            print(f"[Object {idx}] ⚠️  LPR timeout after {lpr_elapsed:.2f}s")
            lpr_results = []
        except Exception as e:
            print(f"[Object {idx}] LPR error: {e}")
            lpr_results = []

        try:
            mm_label = f_mm.result(timeout=mm_timeout)
            mm_elapsed = time.time() - mm_start
            print(f"[Object {idx}] Make/model completed in {mm_elapsed:.2f}s")
        except concurrent.futures.TimeoutError:
            mm_elapsed = time.time() - mm_start
            print(f"[Object {idx}] ⚠️  Make/model timeout after {mm_elapsed:.2f}s")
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

# ---- result handler (main thread safe) ----
def handle_vehicle_result(result: Dict[str,Any]):
    """
    Called in YOLO worker thread when per-object future completes.
    You can push to a results queue, annotate frames, or call an async form fill function.
    Keep it quick.
    """
    print("Vehicle result:", result["index"], result["bbox"], result["make_model"], result["lpr"])

# ---- Pipeline builder: try hardware decode then fallback ----
def build_pipeline(rtsp_url: str) -> Gst.Pipeline:
    """
    Returns Gst.Pipeline. Attempts hardware decode (vtdec_hw) first, else avdec_h264.
    Uses appsink delivering BGR raw frames.
    """
    # Try VideoToolbox hardware decode name (varies by distro/build)
    hw_decode_elem = "vtdec_hw"  # sometimes 'vtdec' or 'vtdec_hw'
    # Build pipeline string - we will attempt vtdec_hw, but put fallback in code if parse fails
    pipeline_template = (
        'rtspsrc location={url} latency=200 ! '
        'rtph264depay ! h264parse ! {decoder} ! '
        'videoconvert ! video/x-raw,format=BGR ! '
        'appsink name=appsink emit-signals=true max-buffers=1 drop=true'
    )
    # Try hardware first
    pipeline_str = pipeline_template.format(url=rtsp_url, decoder=hw_decode_elem)
    try:
        pipeline = Gst.parse_launch(pipeline_str)
        # quick sanity check: ensure appsink exists
        if not pipeline.get_by_name("appsink"):
            raise RuntimeError("appsink not in pipeline (hardware path)")
        print("Using hardware decode pipeline:", pipeline_str)
        return pipeline
    except Exception as e:
        print(f"Hardware decode failed ({e}), falling back to software decode...")
        # fallback to software decode (avdec_h264)
        pipeline_str = pipeline_template.format(url=rtsp_url, decoder="avdec_h264")
        try:
            pipeline = Gst.parse_launch(pipeline_str)
            print("Using software decode pipeline (fallback):", pipeline_str)
            return pipeline
        except Exception as e2:
            print(f"Failed to create pipeline: {e2}")
            raise

# ---- main / startup ----
def main():
    pipeline = build_pipeline(RTSP_URL)
    appsink = pipeline.get_by_name("appsink")
    if appsink is None:
        print("appsink not found, aborting")
        return

    # Connect the appsink 'new-sample' event to on_new_sample callback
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
    print("Pipeline PLAYING. Press Ctrl-C to stop.")

    # Use GLib MainLoop so GStreamer runs properly
    loop = GLib.MainLoop()
    try:
        loop.run()
    except KeyboardInterrupt:
        print("Interrupted, shutting down...")
    finally:
        terminate.set()
        pipeline.set_state(Gst.State.NULL)
        print("Pipeline stopped.")

if __name__ == "__main__":
    main()
