import os
from PIL import Image
import json
import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision.transforms as transforms
import timm
from huggingface_hub import hf_hub_download

IMG_SIZE = 384
MODEL_NAMES = ["fold1.pth", "fold2.pth", "fold3.pth"]
REPO_ID = "myneighborh/vehicle-model-classifier"
MODEL_DIR = "model"
SAMPLE_DIR = "sample"

class BaseModel(nn.Module):
    def __init__(self, num_classes):
        super(BaseModel, self).__init__()
        self.backbone = timm.create_model(
            'convnext_base.fb_in22k_ft_in1k_384',
            pretrained=True,
            features_only=False
        )
        self.feature_dim = self.backbone.head.in_features
        self.backbone.head = nn.Identity()
        self.pool = nn.AdaptiveAvgPool2d((1, 1))
        self.flatten = nn.Flatten()
        self.head = nn.Linear(self.feature_dim, num_classes)

    def forward(self, x):
        x = self.backbone.forward_features(x)
        x = self.pool(x)
        x = self.flatten(x)
        x = self.head(x)
        return x

def build_model(model_path, num_classes, device):
    model = BaseModel(num_classes=num_classes)
    checkpoint = torch.load(model_path, map_location=device)

    if 'model_state_dict' in checkpoint:
        model.load_state_dict(checkpoint['model_state_dict'], assign=True)
    else:
        model.load_state_dict(checkpoint, assign=True)

    model.to(device)
    model.eval()
    return model

def setup_environment():
    device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
    submission_df = pd.read_csv("class_list.csv")
    class_names = submission_df.columns.tolist()
    return device, class_names


def download_models(model_names, model_dir, repo_id):
    os.makedirs(model_dir, exist_ok=True)
    for name in model_names:
        local_path = os.path.join(model_dir, name)
        if not os.path.exists(local_path):
            print(f"Downloading {name} from HF hub...")
            hf_hub_download(repo_id=repo_id, filename=name, local_dir=model_dir, local_dir_use_symlinks=False)
            print(f"Downloaded {name}")


def load_models(model_names, model_dir, num_classes, device):
    models = []
    for model_file in model_names:
        model = BaseModel(num_classes=num_classes)
        path = os.path.join(model_dir, model_file)
        checkpoint = torch.load(path, map_location=device)
        if 'model_state_dict' in checkpoint:
            model.load_state_dict(checkpoint['model_state_dict'], assign=True)
        else:
            model.load_state_dict(checkpoint, assign=True)
        model.to(device)
        model.eval()
        models.append(model)
    return models


def get_transform(img_size):
    mean = [0.485, 0.456, 0.406]
    std = [0.229, 0.224, 0.225]
    return transforms.Compose([
        transforms.Resize((img_size, img_size)),
        transforms.ToTensor(),
        transforms.Normalize(mean, std)
    ])

def load_translation():
    with open("app/models/translated_classes.json") as f:
      return json.load(f)

# Cache models, transform, and label_map at module level
_cached_models = None
_cached_transform = None
_cached_label_map = None
_cached_device = None
_cached_class_names = None

def _initialize_models():
    """Initialize models once and cache them."""
    global _cached_models, _cached_transform, _cached_label_map, _cached_device, _cached_class_names
    
    if _cached_models is not None:
        return  # Already initialized
    
    print("Initializing vehicle classification models (one-time setup)...")
    _cached_device, _cached_class_names = setup_environment()
    download_models(MODEL_NAMES, MODEL_DIR, REPO_ID)
    _cached_models = load_models(MODEL_NAMES, MODEL_DIR, len(_cached_class_names), _cached_device)
    _cached_transform = get_transform(IMG_SIZE)
    _cached_label_map = load_translation()
    print("Vehicle classification models loaded.")

def classify_vehicle(image):
    """
    image: PIL.Image or numpy array (HWC)
    returns best label (string)
    """
    # Initialize models if not already done
    _initialize_models()
    
    image = image.convert("RGB")
    input_tensor = _cached_transform(image).unsqueeze(0).to(_cached_device)

    ensemble_probs = []
    for model in _cached_models:
        with torch.no_grad():
            output = model(input_tensor)
            prob = F.softmax(output, dim=1)
            ensemble_probs.append(prob.cpu())

    final_probs = torch.stack(ensemble_probs).mean(dim=0).squeeze()
    pred_label = _cached_class_names[final_probs.argmax().item()]
    return _cached_label_map[pred_label]


# # app/make_model.py
# import torch
# import timm
# import torch.nn.functional as F
# from PIL import Image
# import torchvision.transforms as T
# import os
# import json

# # Device (MPS-friendly float32)
# device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")

# # Location of .pth weights in your project
# WEIGHTS = [
#     "app/models/fold1.pth",
#     "app/models/fold2.pth",
#     "app/models/fold3.pth",
# ]

# # Load label mapping (from HF model config)
# def get_label_map():
#     with open("app/models/translated_classes.json") as f:
#       label_map = json.load(f)
#       return label_map

# label_map = get_label_map()

# ID2LABEL = {index : value for index, (key, value) in enumerate(label_map.items())}

# # Preprocessing pipeline (matches ConvNeXt training)
# transform = T.Compose([
#     T.Resize((224, 224)),
#     T.ToTensor(),
#     T.Normalize(
#         mean=(0.485, 0.456, 0.406),
#         std=(0.229, 0.224, 0.225),
#     ),
# ])

# def load_models():
#     models = []
#     for weight_path in WEIGHTS:
#         if not os.path.exists(weight_path):
#             print(f"❌ Missing weight file: {weight_path}")
#             continue

#         model = timm.create_model(
#             "convnext_base",
#             pretrained=False,
#             num_classes=len(ID2LABEL),
#         )

#         state = torch.load(weight_path, map_location="cpu")
#         model.load_state_dict(state, strict=False)
#         model.to(device)
#         model.eval()
#         models.append(model)

#     if not models:
#         raise RuntimeError("No models loaded - missing .pth files")

#     return models

# MODELS = load_models()


# def classify_vehicle(image):
#     """
#     image: PIL.Image or numpy array (HWC)
#     returns best label (string)
#     """
    
#     image = image.convert("RGB")
#     input_tensor = transform(image).unsqueeze(0).to(device)

#     ensemble_probs = []
#     for model in MODELS:
#         with torch.no_grad():
#             output = model(input_tensor)
#             prob = F.softmax(output, dim=1)
#             ensemble_probs.append(prob.cpu())

#     final_probs = torch.stack(ensemble_probs).mean(dim=0).squeeze()
#     pred_label = class_names[final_probs.argmax().item()]
#     return label_map[pred_label]


# from transformers import AutoFeatureExtractor, AutoModelForImageClassification, AutoImageProcessor
# import torch
# from PIL import Image

# # # Hugging Face model for car make/model classification
# # MODEL_NAME = "therealcyberlord/stanford-car-vit-patch16"

# # Load Stanford Cars pretrained model
# MODEL_NAME = "tanganke/clip-vit-base-patch32_stanford-cars"

# device = "mps" if torch.backends.mps.is_available() else "cpu"

# # Load model and feature extractor
# # extractor = AutoFeatureExtractor.from_pretrained(MODEL_NAME)
# processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
# model = AutoModelForImageClassification.from_pretrained(MODEL_NAME)
# model.to(device)
# model.eval()

# def classify_vehicle(image: Image.Image) -> str:
#     """
#     Classify vehicle make/model from a PIL image.

#     Args:
#         image: PIL.Image cropped vehicle image

#     Returns:
#         str: predicted vehicle make and model
#     """
#     # Convert image to RGB just in case
#     image = image.convert("RGB")
    
#     # Prepare inputs
#     # inputs = extractor(images=image, return_tensors="pt").to(device)
#     inputs = processor(images=image, return_tensors="pt")

#     # Inference
#     with torch.no_grad():
#         outputs = model(**inputs)
#         predicted_class = torch.argmax(outputs.logits, dim=-1).item()

#     # Map class index to label
#     label = model.config.id2label[predicted_class]
#     return label

