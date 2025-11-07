import os
import requests
from tqdm import tqdm

# Where to save
SAVE_DIR = "app/models"
os.makedirs(SAVE_DIR, exist_ok=True)

# Files to download
FILES = [
    "fold1.pth",
    "fold2.pth",
    "fold3.pth",
]

BASE_URL = "https://huggingface.co/myneighborh/vehicle-model-classifier/resolve/main/"

def download_file(url, dest_path):
    if os.path.exists(dest_path):
        print(f"✅ {dest_path} already exists, skipping.")
        return
    
    print(f"⬇️ Downloading {url}")
    response = requests.get(url, stream=True)
    response.raise_for_status()

    total = int(response.headers.get('content-length', 0))
    with open(dest_path, "wb") as f, tqdm(
        desc=os.path.basename(dest_path),
        total=total,
        unit="iB",
        unit_scale=True,
        unit_divisor=1024,
    ) as bar:
        for data in response.iter_content(chunk_size=1024):
            size = f.write(data)
            bar.update(size)

    print(f"✅ Saved to {dest_path}")


if __name__ == "__main__":
    for fname in FILES:
        url = BASE_URL + fname
        dest = os.path.join(SAVE_DIR, fname)
        try:
            download_file(url, dest)
        except Exception as e:
            print(f"❌ Failed: {fname} – {e}")
