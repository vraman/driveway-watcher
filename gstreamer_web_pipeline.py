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
from app.polygon import is_over_driveway, driveway_poly
from app.lpr import read_plate
from app.make_model import classify_vehicle
from app.scene import describe_scene_gemma
from app.frame_annotator import FrameAnnotator

# Import web server components
import web_server

# Initialize GStreamer
Gst.init(None)

# ------------- CONFIG -------------
RTSP_URL = "rtsp://REDACTED:REDACTED@your-camera-ip:554/stream1"
QUEUE_MAX = 2                 # tiny queue
TARGET_FPS = 5.0              # throttle to ~5 FPS
DEVICE = "mps" if (hasattr(__import__("torch"), "backends") and __import__("torch").backends.mps.is_available()) else "cpu"
YOLO_WORKER_COUNT = 1         # YOLO inference threads (typically 1)
MAX_OBJ_WORKERS = 4           # parallel workers for per-object tasks (LPR + make/model)
ENABLE_SCENE_DESCRIPTION = True  # Set to False to disable scene description (major speedup)
SCENE_DESCRIPTION_INTERVAL = 5  # Run scene description every N frames
DUMP_CROPS_DIR = "tmp_crops"
os.makedirs(DUMP_CROPS_DIR, exist_ok=True)

# Timeout configuration
FIRST_RUN_TIMEOUT = 180.0
NORMAL_RUN_TIMEOUT = 60.0
SCENE_DESC_CHECK_TIMEOUT = 10.0

# Web server configuration
WEB_SERVER_PORT = 5000
WEB_SERVER_HOST = "0.0.0.0"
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

    while not terminate.is_set():
        try:
            frame = frame_queue.get(timeout=0.5)
        except queue.Empty:
            continue

        now = time.time()
        if interval > 0 and (now - last_ts) < interval:
            continue
        last_ts = now

        # Run YOLO detection
        print(f"[YOLO Worker] Processing frame {frame.shape}")
        detections = detect_objects(frame)
        print(f"[YOLO Worker] Found {len(detections)} detections")

        vehicle_detections = [d for d in detections if d.get("cls_name") in ("car","truck","bus","motorbike")]

        # Scene description (optional)
        scene_future = None
        scene_description = None
        if ENABLE_SCENE_DESCRIPTION and (frame_count % SCENE_DESCRIPTION_INTERVAL == 0):
            yolo_summary = []
            for obj in detections:
                cls_name = obj['cls_name']
                bbox = obj['bbox']
                x1, y1, x2, y2 = map(int, bbox)
                yolo_summary.append(f"{cls_name} at [{x1},{y1},{x2},{y2}]")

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

            scene_future = obj_executor.submit(describe_scene_gemma, frame, scene_prompt)

        frame_count += 1

        # Process each vehicle
        futures = []
        vehicle_results = []
        for i, det in enumerate(vehicle_detections):
            x1, y1, x2, y2 = map(int, det["bbox"])
            crop_bgr = frame[y1:y2, x1:x2].copy()
            crop_rgb = crop_bgr[..., ::-1]
            pil_crop = Image.fromarray(crop_rgb)

            futures.append(obj_executor.submit(process_vehicle_object, i, det, pil_crop, (x1,y1,x2,y2), first_run))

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

        # Get scene description if available
        if scene_future is not None:
            try:
                scene_description = scene_future.result(timeout=SCENE_DESC_CHECK_TIMEOUT)
                print(f"[Scene] Description: {scene_description}")
            except concurrent.futures.TimeoutError:
                print(f"[Scene] Description still processing (non-blocking)")
            except Exception as e:
                print(f"[Scene] Description error: {e}")

        # Annotate frame with all detection results
        annotated_frame = annotator.annotate_frame(
            frame=frame,
            detections=detections,
            vehicle_results=vehicle_results,
            scene_description=scene_description,
            driveway_poly=driveway_poly
        )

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

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        lpr_start = time.time()
        f_lpr = ex.submit(read_plate_crop, pil_crop)
        mm_start = time.time()
        f_mm  = ex.submit(classify_vehicle, pil_crop)

        lpr_results = []
        mm_label = None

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
