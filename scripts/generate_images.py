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

DEFAULT_MODEL = "gemini-2.5-flash-image"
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
    saved = skipped = failed = 0
    owned_client = None
    try:
        for key in ([args.only] if args.only else PROMPTS):
            path = Path(output_dir) / key
            if path.exists() and not args.force:
                skipped += 1
                print(f"Skipping {key}: already exists")
                continue
            if args.dry_run:
                print(f"Would generate {key} with {args.model}: {PROMPTS[key]}")
                continue
            try:
                if client is None:
                    owned_client = client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model=args.model,
                    contents=PROMPTS[key],
                    config=types.GenerateContentConfig(
                        response_modalities=["IMAGE"],
                        image_config=types.ImageConfig(
                            aspect_ratio="16:9" if key == "hero.jpg" else "4:3",
                        ),
                    ),
                )
                image_bytes = next((
                    part.inline_data.data
                    for candidate in response.candidates or []
                    if candidate.content
                    for part in candidate.content.parts or []
                    if part.inline_data and part.inline_data.data
                ), None)
                if image_bytes is None:
                    reasons = [
                        f"finish_reason={candidate.finish_reason}"
                        for candidate in response.candidates or []
                        if candidate.finish_reason
                    ]
                    if response.prompt_feedback:
                        reasons.append(f"prompt_feedback={response.prompt_feedback}")
                    detail = "; ".join(reasons) or "generation may have been filtered"
                    raise ValueError(f"No image returned for {key}; {detail}")
                with Image.open(BytesIO(image_bytes)) as source:
                    image = source.convert("RGB")
                    image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    image.save(path, format="JPEG", quality=90)
                saved += 1
                print(f"Saved {key}")
            except Exception as exc:
                failed += 1
                # SDK errors may include request details; never echo credentials.
                message = str(exc).replace(api_key, "[redacted]")
                print(
                    f"Image generation failed for {key} ({type(exc).__name__}): {message}",
                    file=sys.stderr,
                )
    finally:
        if owned_client is not None:
            owned_client.close()
    print(f"Saved {saved}, skipped {skipped}, failed {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
