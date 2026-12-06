from unittest.mock import Mock

import pytest


@pytest.mark.django_db
def test_prompt_lists_services_from_db(make_service):
    from assistant.prompt import build_prompt

    make_service()
    make_service(name="Long treatment", minutes=90)
    make_service(name="Premium treatment", price="9999.00", minutes=120)
    prompt = build_prompt("hi")
    assert "Haircut" in prompt
    assert "₹199" in prompt
    assert "199.00" not in prompt
    assert "₹9,999" in prompt
    assert "25 min" in prompt
    assert "1 hr 30 min" in prompt
    assert "2 hours" in prompt
    assert "User: hi" in prompt


@pytest.mark.django_db
def test_prompt_uses_footer_contact_and_policy_hours(client, monkeypatch):
    from assistant.prompt import build_prompt
    from booking import services

    prompt = build_prompt("Where and when?")
    footer = client.get("/").content.decode().split('<footer class="site-footer">')[1].split("</footer>")[0]
    for detail in ("+91 9876XXXXXX", "Numaish Camp, Saharanpur"):
        assert detail in footer
        assert detail in prompt
    assert "Daily · 10:00 am–9:00 pm" in prompt
    assert "99999-88888" not in prompt
    monkeypatch.setattr(services, "SLOT_START_HOUR", 8)
    monkeypatch.setattr(services, "SLOT_END_HOUR", 20)
    assert "Daily · 8:00 am–8:00 pm" in build_prompt("Hours?")


@pytest.mark.django_db
def test_prompt_explains_strict_cancellation_cutoff():
    from assistant.prompt import build_prompt

    prompt = build_prompt("Can I cancel?")
    assert "more than 24 hours before" in prompt
    assert "exactly 24 hours" in prompt


@pytest.mark.django_db
def test_no_api_key_returns_canned_reply(client, settings, monkeypatch):
    settings.GEMINI_API_KEY = ""
    get_client = Mock(side_effect=AssertionError("SDK must not be used"))
    monkeypatch.setattr("assistant.views.get_client", get_client, raising=False)
    response = client.post("/ai/ask", {"message": "hi"}, content_type="application/json")
    assert response.status_code == 200
    assert "contact us" in response.json()["answer"].lower()
    assert "+91 9876XXXXXX" in response.json()["answer"]
    get_client.assert_not_called()


@pytest.fixture
def sdk(settings, monkeypatch):
    settings.GEMINI_API_KEY = "test-only-key"
    fake = Mock()
    fake.models.generate_content.return_value.text = " Salon answer "
    monkeypatch.setattr("assistant.views.get_client", lambda: fake)
    return fake


@pytest.mark.django_db
def test_sdk_uses_configured_model_and_prompt(client, settings, sdk, make_service):
    settings.GEMINI_MODEL = "configured-model"
    make_service()
    response = client.post("/ai/ask", {"message": "hi"}, content_type="application/json")
    assert response.json() == {"success": True, "answer": "Salon answer"}
    kwargs = sdk.models.generate_content.call_args.kwargs
    assert kwargs["model"] == "configured-model"
    assert "Haircut" in kwargs["contents"]
    assert "User: hi" in kwargs["contents"]
    assert kwargs["config"]["temperature"] == 0


@pytest.mark.django_db
def test_sdk_error_returns_generic_message(client, sdk, caplog):
    sdk.models.generate_content.side_effect = RuntimeError("sensitive SDK detail")
    response = client.post("/ai/ask", {"message": "hi"}, content_type="application/json")
    assert response.status_code == 200
    assert response.json()["success"] is False
    assert "sensitive SDK detail" not in response.json()["answer"]
    assert "sensitive SDK detail" in caplog.text


def test_get_not_allowed(client):
    assert client.get("/ai/ask").status_code == 405


@pytest.mark.parametrize("payload", [
    {"message": "x" * 501}, {}, {"message": ""}, {"message": "   "},
    {"message": None}, {"message": 123}, {"message": []}, [], None,
])
def test_invalid_message_rejected(client, sdk, payload):
    import json

    response = client.post("/ai/ask", json.dumps(payload), content_type="application/json")
    assert response.status_code == 400
    assert response.json()["success"] is False
    sdk.models.generate_content.assert_not_called()


def test_message_over_500_chars_rejected(client):
    response = client.post("/ai/ask", {"message": "x" * 501}, content_type="application/json")
    assert response.status_code == 400


@pytest.mark.parametrize("body", ["{", b"\xff"])
def test_malformed_json_rejected(client, sdk, body):
    response = client.post("/ai/ask", body, content_type="application/json")
    assert response.status_code == 400
    assert response.json()["success"] is False
    sdk.models.generate_content.assert_not_called()


@pytest.mark.django_db
def test_500_char_message_allowed(client, sdk):
    response = client.post("/ai/ask", {"message": "x" * 500}, content_type="application/json")
    assert response.status_code == 200
    assert response.json()["success"] is True


@pytest.mark.django_db
def test_rate_limit_20_per_session_per_hour(client, sdk, time_machine):
    from django.test import Client

    time_machine.move_to("2026-12-07 09:00:00+05:30", tick=False)
    for _ in range(20):
        assert client.post("/ai/ask", {"message": "hi"}, content_type="application/json").status_code == 200
    time_machine.shift(3599)
    limited = client.post("/ai/ask", {"message": "hi"}, content_type="application/json")
    assert limited.status_code == 429
    assert limited.json()["success"] is False
    assert sdk.models.generate_content.call_count == 20
    assert Client().post("/ai/ask", {"message": "hi"}, content_type="application/json").status_code == 200
    time_machine.shift(1)
    assert client.post("/ai/ask", {"message": "hi"}, content_type="application/json").status_code == 200
