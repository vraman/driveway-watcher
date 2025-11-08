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
    # Check for CUDA, then MPS (Apple Silicon), then fall back to CPU
    if torch.cuda.is_available():
        device = torch.device('cuda')
        print("Using CUDA for vehicle classification")
    elif hasattr(torch.backends, 'mps') and torch.backends.mps.is_available():
        device = torch.device('mps')
        print("Using MPS (Apple Silicon) for vehicle classification")
    else:
        device = torch.device('cpu')
        print("Using CPU for vehicle classification (this may be slow)")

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


