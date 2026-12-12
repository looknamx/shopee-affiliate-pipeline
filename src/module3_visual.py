import io
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

import requests
from google import genai
from google.genai import types
from PIL import Image, ImageFilter, ImageOps
from tenacity import retry, stop_after_attempt, wait_exponential

TARGET_W, TARGET_H = 1080, 1920


def smart_resize_9_16(img: Image.Image, mode: str = "pad_blur") -> Image.Image:
    """Resize/crop/pad any image to exact 1080x1920 (9:16)."""
    img = img.convert("RGB")
    if mode == "crop":
        return ImageOps.fit(img, (TARGET_W, TARGET_H), method=Image.Resampling.LANCZOS)

    bg = ImageOps.fit(img, (TARGET_W, TARGET_H), method=Image.Resampling.LANCZOS)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=32))

    fg = img.copy()
    fg.thumbnail((TARGET_W - 60, TARGET_H - 220), Image.Resampling.LANCZOS)
    x = (TARGET_W - fg.width) // 2
    y = (TARGET_H - fg.height) // 2
    bg.paste(fg, (x, y))
    return bg


def download_reference_image(image_url: str, save_path: Path) -> Optional[Path]:
    if not image_url:
        return None
    resp = requests.get(image_url, timeout=30)
    resp.raise_for_status()
    img = Image.open(io.BytesIO(resp.content))
    img.convert("RGB").save(save_path, format="PNG")
    return save_path


class BaseImageGenerator(ABC):
    @abstractmethod
    def generate(self, prompt: str, ref_image_path: Optional[Path], out_path: Path) -> Path:
        pass


class NanoBananaImageGenerator(BaseImageGenerator):
    """Option A: Nano Banana (gemini-2.5-flash-image) for 9:16 generation & product placement."""

    def __init__(self, client: genai.Client, model: str = "gemini-2.5-flash-image"):
        self.client = client
        self.model = model

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=15))
    def generate(self, prompt: str, ref_image_path: Optional[Path], out_path: Path) -> Path:
        contents = []
        if ref_image_path and ref_image_path.exists():
            contents.append(Image.open(ref_image_path))
            full_prompt = (
                f"Place the exact product from the reference image naturally into this 9:16 vertical scene. "
                f"Keep product details accurate. Scene: {prompt}"
            )
        else:
            full_prompt = f"Vertical 9:16 commercial product photography, photorealistic: {prompt}"
        contents.append(full_prompt)

        res = self.client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio="9:16"),
            ),
        )
        for part in res.candidates[0].content.parts:
            if part.inline_data is not None:
                img = Image.open(io.BytesIO(part.inline_data.data))
                smart_resize_9_16(img, mode="crop").save(out_path, format="PNG")
                return out_path
        raise RuntimeError("Nano Banana returned no image data")


class ImagenGenerator(BaseImageGenerator):
    """Option B: Google Imagen API (imagen-3.0-generate-002)."""

    def __init__(self, client: genai.Client, model: str = "imagen-3.0-generate-002"):
        self.client = client
        self.model = model

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=2, max=15))
    def generate(self, prompt: str, ref_image_path: Optional[Path], out_path: Path) -> Path:
        res = self.client.models.generate_images(
            model=self.model,
            prompt=f"Vertical 9:16 commercial photography: {prompt}",
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="9:16",
                output_mime_type="image/png",
            ),
        )
        img_bytes = res.generated_images[0].image.image_bytes
        img = Image.open(io.BytesIO(img_bytes))
        smart_resize_9_16(img, mode="crop").save(out_path, format="PNG")
        return out_path


def prepare_scene_images(
    client: genai.Client,
    scenes: list,
    images_dir: Path,
    ref_image_path: Optional[Path] = None,
    backend: str = "nano_banana",
) -> dict:
    """Generate or adapt 1080x1920 images for all scenes with checkpointing."""
    generator: BaseImageGenerator = (
        ImagenGenerator(client) if backend == "imagen" else NanoBananaImageGenerator(client)
    )
    scene_images = {}

    for scene in scenes:
        sid = scene["scene_id"]
        out_path = images_dir / f"scene_{sid:02d}.png"
        if out_path.exists():
            scene_images[sid] = out_path
            continue

        try:
            generator.generate(scene["visual_prompt"], ref_image_path, out_path)
        except Exception as e:
            print(f"Image Gen scene {sid} failed ({e}) -> falling back to reference/blank image")
            if ref_image_path and ref_image_path.exists():
                smart_resize_9_16(Image.open(ref_image_path), mode="pad_blur").save(out_path)
            else:
                Image.new("RGB", (TARGET_W, TARGET_H), color=(28, 28, 35)).save(out_path)

        scene_images[sid] = out_path

    return scene_images
