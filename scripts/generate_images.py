"""Generate salon photos: python scripts/generate_images.py --dry-run."""

import argparse
from io import BytesIO
import os
import sys

from google import genai
from google.genai import types
from PIL import Image
from pathlib import Path

if __package__:
    from .image_prompts import PROMPTS
else:
    from image_prompts import PROMPTS

DEFAULT_MODEL = "imagen-4.0-generate-001"
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "static" / "images"


def main(argv=None, *, client=None, output_dir=OUTPUT_DIR):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--only", choices=tuple(PROMPTS))
    args = parser.parse_args(argv)
    api_key = os.environ.get("GEMINI_API_KEY")
    if not args.dry_run and not api_key:
        print("GEMINI_API_KEY must be set in the environment.", file=sys.stderr)
        return 1
    owned_client = None
    try:
        for key in ([args.only] if args.only else PROMPTS):
            path = Path(output_dir) / key
            if path.exists() and not args.force:
                print(f"Skipping {key}: already exists")
                continue
            if args.dry_run:
                print(f"Would generate {key} with {args.model}: {PROMPTS[key]}")
                continue
            if client is None:
                owned_client = client = genai.Client(api_key=api_key)
            response = client.models.generate_images(
                model=args.model,
                prompt=PROMPTS[key],
                config=types.GenerateImagesConfig(
                    number_of_images=1, output_mime_type="image/jpeg",
                ),
            )
            images = response.generated_images
            if not images or not images[0].image or not images[0].image.image_bytes:
                raise ValueError(f"No image returned for {key}; generation may have been filtered.")
            with Image.open(BytesIO(images[0].image.image_bytes)) as source:
                image = source.convert("RGB")
                image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
                path.parent.mkdir(parents=True, exist_ok=True)
                image.save(path, format="JPEG", quality=90)
            print(f"Saved {key}")
    except Exception as exc:
        # SDK errors may include request details; never echo credentials.
        print(f"Image generation failed ({type(exc).__name__}).", file=sys.stderr)
        return 1
    finally:
        if owned_client is not None:
            owned_client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
