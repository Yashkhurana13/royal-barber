from unittest.mock import Mock

import pytest


@pytest.fixture(autouse=True)
def twilio_client(monkeypatch):
    client = Mock()
    monkeypatch.setattr("twilio.rest.Client", client)

    def refuse_network(*args, **kwargs):
        raise AssertionError("OTP tests must not call Twilio over the network")

    monkeypatch.setattr(
        "twilio.http.http_client.TwilioHttpClient.request", refuse_network
    )
    return client
