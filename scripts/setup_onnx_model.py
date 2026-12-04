import pathlib
import shutil
from huggingface_hub import hf_hub_download

cached_file = hf_hub_download(
    repo_id="louisJLN/yolo8-fashionpedia",
    filename="results/yolov8n-fashionpedia-1.onnx"
)
print("Cached file:", cached_file)

dest_dir = pathlib.Path(__file__).resolve().parent.parent / "backend-ai" / "models"
dest_dir.mkdir(parents=True, exist_ok=True)
dest_file = dest_dir / "yolov8n_garment.onnx"

shutil.copy2(cached_file, dest_file)
print("Copied to:", dest_file)
print("File size:", dest_file.stat().st_size, "bytes")
