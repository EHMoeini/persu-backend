"""SMS delivery adapters for phone verification codes."""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings


class SmsDeliveryError(Exception):
    """The SMS provider could not accept or deliver the message."""


class MockSmsProvider:
    """No-op provider used by local development and the test suite."""

    name = "mock"

    def send_otp(self, phone_e164: str, code: str) -> None:
        # Deliberately do not log the code. In mock mode the code is the
        # configured AUTH_OTP_MOCK_CODE, and no message leaves the process.
        return None


class KavenegarSmsProvider:
    """Kavenegar OTP delivery over the public REST API."""

    name = "kavenegar"
    base_url = "https://api.kavenegar.com/v1"

    def __init__(
        self,
        *,
        api_key: str,
        sender: str,
        template: str = "",
        message_template: str = "",
        timeout: int = 10,
    ) -> None:
        self.api_key = api_key
        self.sender = sender
        self.template = template
        self.message_template = message_template
        self.timeout = timeout

    def _post(self, method: str, params: dict[str, str]) -> dict:
        url = f"{self.base_url}/{self.api_key}/{method}"
        request = Request(
            f"{url}?{urlencode(params)}",
            headers={"Accept": "application/json"},
            method="GET",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError):
            raise SmsDeliveryError("SMS provider request failed.") from None

        return payload if isinstance(payload, dict) else {}

    def send_otp(self, phone_e164: str, code: str) -> None:
        # Kavenegar expects the recipient in local/national format. Convert the
        # normalized E.164 value back to the common 09... form for Iran.
        receptor = phone_e164
        if receptor.startswith("+98"):
            receptor = f"0{receptor[3:]}"

        if self.template:
            method = "verify/lookup.json"
            params = {
                "receptor": receptor,
                "token": code,
                "template": self.template,
            }
        else:
            method = "sms/send.json"
            params = {
                "receptor": receptor,
                "sender": self.sender,
                "message": self.message_template.format(code=code),
            }

        payload = self._post(method, params)
        result = payload.get("return") if isinstance(payload, dict) else None
        if not isinstance(result, dict) or result.get("status") != 200:
            raise SmsDeliveryError("SMS provider rejected the message.")


def get_sms_provider():
    """Build the configured provider without caching settings or secrets."""

    if settings.SMS_PROVIDER == "kavenegar":
        return KavenegarSmsProvider(
            api_key=settings.KAVENEGAR_API_KEY,
            sender=settings.KAVENEGAR_SENDER,
            template=settings.KAVENEGAR_OTP_TEMPLATE,
            message_template=settings.KAVENEGAR_OTP_MESSAGE,
            timeout=settings.SMS_REQUEST_TIMEOUT_SECONDS,
        )
    return MockSmsProvider()
