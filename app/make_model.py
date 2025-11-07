from transformers import AutoFeatureExtractor, AutoModelForImageClassification
import torch
from PIL import Image

# Hugging Face model for car make/model classification
MODEL_NAME = "therealcyberlord/stanford-car-vit-patch16"

# Load model and feature extractor
extractor = AutoFeatureExtractor.from_pretrained(MODEL_NAME)
model = AutoModelForImageClassification.from_pretrained(MODEL_NAME)

def classify_vehicle(cropped_img):
    """
    cropped_img: PIL Image or path to cropped vehicle image
    Returns: predicted make/model label string
    """
    if isinstance(cropped_img, str):
        img = Image.open(cropped_img).convert("RGB")
    else:
        img = cropped_img.convert("RGB")
    
    inputs = extractor(images=img, return_tensors="pt")
    with torch.no_grad():
        outputs = model(**inputs)
    
    pred_idx = outputs.logits.argmax(-1).item()
    label = model.config.id2label[pred_idx]
    return label
