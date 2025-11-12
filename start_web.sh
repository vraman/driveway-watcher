#!/bin/bash
# Set library paths for GStreamer and GLib (required for macOS)
export DYLD_LIBRARY_PATH="/opt/homebrew/opt/gstreamer/lib:/opt/homebrew/opt/glib/lib:$DYLD_LIBRARY_PATH"
export GI_TYPELIB_PATH="/opt/homebrew/lib/girepository-1.0:$GI_TYPELIB_PATH"

# Load environment variables from .env if it exists
if [ -f .env ]; then
    set -a
    source .env
    set +a
fi

uv run python gstreamer_web_pipeline.py
