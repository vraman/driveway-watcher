from PIL import Image
import logging
import torch
from transformers import AutoModelForCausalLM, AutoProcessor, BlipProcessor, BlipForConditionalGeneration
import cv2
import numpy as np

logger = logging.getLogger(__name__)

# Cache BLIP model and processor at module level (lazy-loaded)
_cached_blip_processor = None
_cached_blip_model = None
_cached_blip_device = None

def _get_blip_model():
    """Get or create cached BLIP model and processor (loaded on first use)."""
    global _cached_blip_processor, _cached_blip_model, _cached_blip_device

    if _cached_blip_model is None:
        logger.info("Initializing BLIP model (one-time setup)...")
        _cached_blip_device = "mps" if torch.backends.mps.is_available() else "cpu"
        _cached_blip_processor = BlipProcessor.from_pretrained("Salesforce/blip-image-captioning-base", use_fast=True)
        _cached_blip_model = BlipForConditionalGeneration.from_pretrained("Salesforce/blip-image-captioning-base")
        _cached_blip_model.to(_cached_blip_device)
        logger.info("BLIP model loaded.")

    return _cached_blip_processor, _cached_blip_model, _cached_blip_device

def describe_scene_blip(frame: np.ndarray) -> str:
    """
    Returns a text description of the scene in the image.
    Accepts a NumPy array (OpenCV frame).
    """
    processor, model, device = _get_blip_model()
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

    inputs = processor(images=image, return_tensors="pt").to(device)
    out = model.generate(**inputs)
    caption = processor.decode(out[0], skip_special_tokens=True)

    return caption

# Cache Gemma model and processor at module level
_cached_gemma_processor = None
_cached_gemma_model = None
_cached_gemma_device = None

def _get_gemma_model():
    """Get or create cached Gemma model and processor."""
    global _cached_gemma_processor, _cached_gemma_model, _cached_gemma_device

    if _cached_gemma_model is None:
        logger.info("Initializing Gemma model (one-time setup)...")
        MODEL_NAME = "google/gemma-3-4b-it"  # or a local 7B variant
        _cached_gemma_device = "mps" if torch.backends.mps.is_available() else "cpu"

        _cached_gemma_processor = AutoProcessor.from_pretrained(MODEL_NAME)
        _cached_gemma_model = AutoModelForCausalLM.from_pretrained(MODEL_NAME, device_map="auto")
        _cached_gemma_model.to(_cached_gemma_device)
        logger.info("Gemma model loaded.")

    return _cached_gemma_processor, _cached_gemma_model, _cached_gemma_device

def describe_scene_gemma(frame: np.ndarray, prompt: str = None, max_length: int = 256) -> str:
    """
    Describe a scene using Gemma 3 multimodal model.

    Args:
        frame (np.ndarray): OpenCV image (BGR)
        prompt (str, optional): Custom prompt for the model (will be prefixed with <image> token).
        max_length (int, optional): Maximum number of tokens for generation.

    Returns:
        str: Model-generated scene description.
    """
    # Get cached model and processor
    processor, MODEL, DEVICE = _get_gemma_model()

    # Convert frame (BGR) to PIL RGB
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

    # Default prompt if none provided
    # For Gemma 3, we need to include <start_of_image><end_of_image> placeholder where the image should be inserted
    if prompt is None:
        prompt = "<start_of_image><end_of_image>Describe this image in 1-2 concise sentences, focusing on the main subjects and setting."
    elif "<start_of_image>" not in prompt:
        # Add image placeholder at the beginning if not already present
        prompt = f"<start_of_image><end_of_image>{prompt}"

    # Process both image and text together using the processor
    # The processor will expand <start_of_image><end_of_image> into the full sequence of 256 image tokens
    inputs = processor(images=image, text=prompt, return_tensors="pt").to(DEVICE)

    # Generate text with optimized settings for speed
    with torch.no_grad():
        outputs = MODEL.generate(
            **inputs,
            max_new_tokens=max_length,  # Allow full length for complete sentences
            do_sample=False,  # Greedy decoding is faster
            num_beams=1,  # No beam search for speed
        )

    caption = processor.decode(outputs[0], skip_special_tokens=True)

    # Strip the prompt from the output (Gemma echoes the prompt)
    # The prompt text is everything after <end_of_image>
    # Look for the prompt text without image tokens
    prompt_text = prompt.replace("<start_of_image><end_of_image>", "").strip()
    if prompt_text in caption:
        # Split on the prompt text and take everything after it
        parts = caption.split(prompt_text, 1)
        if len(parts) > 1:
            caption = parts[1].strip()

    return caption

