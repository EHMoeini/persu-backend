from __future__ import annotations

import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.test import SimpleTestCase

from apps.accounts.sms import KavenegarSmsProvider, SmsDeliveryError


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


class KavenegarSmsProviderTests(SimpleTestCase):
    def provider(self, *, template: str = "persu-otp") -> KavenegarSmsProvider:
        return KavenegarSmsProvider(
            api_key="test-api-key",
            sender="10004346",
            template=template,
            message_template="کد ورود شما: {code}",
            timeout=3,
        )

    @patch("apps.accounts.sms.urlopen")
    def test_template_delivery_uses_the_expected_endpoint_and_national_phone(
        self,
        urlopen,
    ):
        urlopen.return_value = _FakeResponse(
            {"return": {"status": 200, "message": "ok"}}
        )

        self.provider().send_otp("+989123456789", "654321")

        request = urlopen.call_args.args[0]
        parsed = urlparse(request.full_url)
        self.assertTrue(parsed.path.endswith("/verify/lookup.json"))
        self.assertEqual(
            parse_qs(parsed.query),
            {
                "receptor": ["09123456789"],
                "token": ["654321"],
                "template": ["persu-otp"],
            },
        )
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 3)

    @patch("apps.accounts.sms.urlopen")
    def test_message_delivery_is_used_without_a_template(self, urlopen):
        urlopen.return_value = _FakeResponse(
            {"return": {"status": 200, "message": "ok"}}
        )

        self.provider(template="").send_otp("+989123456789", "654321")

        request = urlopen.call_args.args[0]
        parsed = urlparse(request.full_url)
        self.assertTrue(parsed.path.endswith("/sms/send.json"))
        query = parse_qs(parsed.query)
        self.assertEqual(query["sender"], ["10004346"])
        self.assertEqual(query["receptor"], ["09123456789"])
        self.assertEqual(query["message"], ["کد ورود شما: 654321"])

    @patch("apps.accounts.sms.urlopen")
    def test_provider_rejection_raises_without_exposing_the_api_key(self, urlopen):
        urlopen.return_value = _FakeResponse(
            {"return": {"status": 418, "message": "rejected"}}
        )

        with self.assertRaises(SmsDeliveryError) as caught:
            self.provider().send_otp("+989123456789", "654321")

        self.assertNotIn("test-api-key", str(caught.exception))
