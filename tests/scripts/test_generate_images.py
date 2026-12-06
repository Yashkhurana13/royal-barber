from io import BytesIO

from google.genai import types
from PIL import Image
import pytest

from scripts.generate_images import DEFAULT_MODEL, main
from scripts.image_prompts import PROMPTS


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

    def generate_content(self, *, model, contents, config):
        self.calls.append((model, contents, config))
        buffer = BytesIO()
        Image.new("RGBA", (1600, 800), "brown").save(buffer, format="PNG")
        return types.GenerateContentResponse(candidates=[
            types.Candidate(content=types.Content(parts=[
                types.Part(text="Here is your image"),
                types.Part(inline_data=types.Blob(data=buffer.getvalue(), mime_type="image/png")),
            ]))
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
    assert DEFAULT_MODEL == "gemini-2.5-flash-image"
    for key, (model, contents, config) in zip(PROMPTS, fake.calls, strict=True):
        assert model == DEFAULT_MODEL
        assert contents == PROMPTS[key]
        assert config.response_modalities == ["IMAGE"]
        assert config.image_config.aspect_ratio == ("16:9" if key == "hero.jpg" else "4:3")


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


@pytest.mark.parametrize("response, reason", [
    (types.GenerateContentResponse(prompt_feedback=types.GenerateContentResponsePromptFeedback(
        block_reason="SAFETY", block_reason_message="Blocked by safety filters",
    )), "SAFETY"),
    (types.GenerateContentResponse(candidates=[types.Candidate(finish_reason="IMAGE_SAFETY")]),
     "IMAGE_SAFETY"),
    (types.GenerateContentResponse(), "No image returned"),
])
def test_blocked_response_reports_reason(tmp_path, monkeypatch, capsys, response, reason):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    class BlockedClient(FakeClient):
        def generate_content(self, **kwargs):
            return response

    assert main(["--only", "hero.jpg"], client=BlockedClient(), output_dir=tmp_path) == 1
    assert reason in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_failure_is_redacted_and_other_images_continue(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")

    class FailingClient(FakeClient):
        def generate_content(self, **kwargs):
            if kwargs["contents"] == PROMPTS["hero.jpg"]:
                raise RuntimeError("Request with fake-key failed: fake-key")
            return super().generate_content(**kwargs)

    fake = FailingClient()
    assert main([], client=fake, output_dir=tmp_path) == 1
    captured = capsys.readouterr()
    assert "Image generation failed for hero.jpg (RuntimeError): " in captured.err
    assert "Request with [redacted] failed: [redacted]" in captured.err
    assert "fake-key" not in captured.err
    assert "Saved 9, skipped 0, failed 1" in captured.out
    assert {str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*.jpg")} == EXPECTED_PATHS - {"hero.jpg"}
