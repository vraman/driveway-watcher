#!/bin/bash
# Start GStreamer web pipeline with proper environment variables

export DYLD_LIBRARY_PATH="/opt/homebrew/lib:$DYLD_LIBRARY_PATH"
export PKG_CONFIG_PATH="/opt/homebrew/lib/pkgconfig:$PKG_CONFIG_PATH"
export GST_PLUGIN_PATH="/opt/homebrew/lib/gstreamer-1.0:$GST_PLUGIN_PATH"
export GST_PLUGIN_SYSTEM_PATH="/opt/homebrew/lib/gstreamer-1.0"

cd /Users/vraman/dev/driveway-vision
uv run python gstreamer_web_pipeline.py
