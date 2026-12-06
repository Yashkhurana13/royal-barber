from io import BytesIO

from google.genai import types
from PIL import Image

from scripts.generate_images import main


def test_dry_run_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    fake = FakeClient()
    assert main(["--dry-run"], client=fake, output_dir=tmp_path) == 0
    assert fake.calls == []
    assert list(tmp_path.iterdir()) == []


EXPECTED_PATHS = {
    "hero.jpg", "default.jpg", "services/haircut.jpg", "services/beard-trim.jpg",
    "services/facial.jpg", "services/hair-wash.jpg", "services/shaving.jpg",
    "services/hair-colour.jpg", "services/kids-haircut.jpg", "services/groom-package.jpg",
}


class FakeClient:
    def __init__(self):
        self.models = self
        self.calls = []

    def generate_images(self, *, model, prompt, config):
        self.calls.append((model, prompt, config))
        buffer = BytesIO()
        Image.new("RGBA", (1600, 800), "brown").save(buffer, format="PNG")
        return types.GenerateImagesResponse(generated_images=[
            types.GeneratedImage(image=types.Image(image_bytes=buffer.getvalue()))
        ])


def test_writes_all_ten_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    fake = FakeClient()
    assert main([], client=fake, output_dir=tmp_path) == 0
    assert {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.jpg")} == EXPECTED_PATHS
    for path in tmp_path.rglob("*.jpg"):
        assert path.stat().st_size > 0
        with Image.open(path) as image:
            assert image.format == "JPEG"
            assert image.size == (1200, 600)
    assert len(fake.calls) == 10


def test_skips_existing_without_force(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    path = tmp_path / "hero.jpg"
    path.write_bytes(b"existing")
    fake = FakeClient()
    assert main(["--only", "hero.jpg"], client=fake, output_dir=tmp_path) == 0
    assert path.read_bytes() == b"existing"
    assert fake.calls == []
    assert main(["--only", "hero.jpg", "--force", "--model", "custom-model"],
                client=fake, output_dir=tmp_path) == 0
    assert path.read_bytes() != b"existing"
    assert fake.calls[0][0] == "custom-model"


def test_missing_api_key_exits_nonzero(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert main([], output_dir=tmp_path) != 0
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_filtered_response_fails_without_writing(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    class FilteredClient:
        @property
        def models(self):
            return self

        def generate_images(self, **kwargs):
            return types.GenerateImagesResponse(generated_images=[
                types.GeneratedImage(rai_filtered_reason="Filtered")
            ])

    assert main(["--only", "hero.jpg"], client=FilteredClient(), output_dir=tmp_path) == 1
    assert list(tmp_path.iterdir()) == []
