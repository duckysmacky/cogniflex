import io
import json
from pathlib import Path

import numpy as np
import timm
import torch
from PIL import Image, ImageOps
from safetensors.torch import load_file


class PhotoDetector:
    """A calibrated real/AI image classifier. Input size and normalization come from the model's config.json."""

    def __init__(self, model_weights_path: str, model_config_path: str) -> None:
        self.config = json.loads(Path(model_config_path).read_text())
        size = self.config["image_size"]
        extra = {"img_size": size} if self.config["architecture"].startswith("vit") else {}

        self.model = timm.create_model(self.config["architecture"], pretrained=False, num_classes=1, **extra)
        self.model.load_state_dict({k: v.float() for k, v in load_file(model_weights_path).items()})
        self.model.eval()

        self.mean = torch.tensor(self.config["mean"]).view(3, 1, 1)
        self.std = torch.tensor(self.config["std"]).view(3, 1, 1)

    def predict_picture(self, image_bytes: bytes) -> tuple[float, int]:
        probability = self.ai_probability(image_bytes)
        return max(probability, 1 - probability), int(probability >= 0.5)

    def ai_probability(self, image_bytes: bytes) -> float:
        size = self.config["image_size"]
        image = load_rgb(image_bytes).resize((size, size), Image.Resampling.BICUBIC)
        pixels = torch.from_numpy(np.array(image)).permute(2, 0, 1).float() / 255

        with torch.inference_mode():
            logit = self.model(((pixels - self.mean) / self.std).unsqueeze(0)).item()

        return torch.sigmoid(torch.tensor(logit * self.config["logit_scale"] + self.config["logit_bias"])).item()


def load_rgb(image_bytes: bytes) -> Image.Image:
    """Decode like the training code: apply EXIF rotation and put transparent images on white."""
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
    return image.convert("RGB")
