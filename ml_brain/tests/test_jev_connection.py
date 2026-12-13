"""Verify the single-request probe with a fake HTTPS connection and no Rust process."""

import json
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from ml_brain.scripts.ml_brains_provider_probe import main


_KEY = "probe-key-sentinel"


def _reply(choice, usage=None):
    return json.dumps({
        "answers": {"decision": {"type": "choice", "choice": choice}},
        "model": _KEY,
        "usage": usage,
    }).encode()


class JevConnectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TYPESAFE_API_KEY": _KEY}))
        self.connect = self.enterContext(patch("ml_brain.backends.jev_transport.HTTPSConnection"))

    def _invoke(self, *, status=200, data=b"{}", error=None, key=_KEY):
        connection = self.connect.return_value
        connection.reset_mock()
        connection.getresponse.side_effect = error
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = status
        response.length = 0
        response.read1.side_effect = [data, b""]
        with patch.dict(os.environ, {"TYPESAFE_API_KEY": key}), redirect_stdout(StringIO()) as out:
            code = main(["--provider", "jev"])
        report = out.getvalue()
        self.assertNotIn(_KEY, report)
        self.assertNotIn("Bearer", report)
        if code != 2:
            connection.request.assert_called_once()
            connection.close.assert_called_once()
            self.assertIn("Requests: 1", report)
        return code, report

    def test_wire_and_usage(self):
        code, report = self._invoke(data=_reply("produce_food", {
            "input_tokens": 25, "output_tokens": 4, "cached_tokens": 0,
        }))
        self.assertEqual(code, 0)
        args, kwargs = self.connect.return_value.request.call_args
        self.assertEqual(args, ("POST", "/v1/systemone"))
        body = json.loads(kwargs["body"])
        self.assertEqual(body["model"], "jev-1.14.0")
        self.assertEqual(set(body["questions"]), {"decision"})
        self.assertEqual(set(body["questions"]["decision"]["criteria"]), {"produce_food", "produce_wood"})
        self.assertNotIn(_KEY, repr(body))
        for field in ("HTTP status: 200", "Response validation: OK", "Selected option: produce_food",
                      "Input tokens: 25", "Output tokens: 4", "Cached tokens: 0", "Latency:", "RESULT: PASS"):
            self.assertIn(field, report)

    def test_other_valid_option_and_unknown_usage(self):
        code, report = self._invoke(data=_reply("produce_wood"))
        self.assertEqual(code, 0)
        self.assertIn("Selected option: produce_wood", report)
        self.assertEqual(report.count("tokens: unknown"), 3)

    def test_bad_choice_preserves_confirmed_usage(self):
        code, report = self._invoke(data=_reply(_KEY, {"input_tokens": 15, "output_tokens": _KEY}))
        self.assertEqual(code, 1)
        self.assertIn("Input tokens: 15", report)
        self.assertIn("Output tokens: unknown", report)

    def test_bad_configuration_does_not_connect(self):
        for key in ("", _KEY + "\nheader"):
            code, report = self._invoke(key=key)
            self.assertEqual(code, 2)
            self.assertIn("Configuration error", report)
            self.assertIn("Requests: 0", report)
        self.connect.assert_not_called()

    def test_http_errors_do_not_read_body_or_retry(self):
        for status, category in ((401, "authentication"), (402, "billing"), (403, "access denied"),
                                 (429, "rate limit"), (503, "provider")):
            with self.subTest(status=status):
                code, report = self._invoke(status=status, data=_KEY.encode())
                self.assertEqual(code, 1)
                self.assertIn(f"HTTP status: {status}", report)
                self.assertIn(category, report)
                self.connect.return_value.getresponse.return_value.__enter__.return_value.read1.assert_not_called()

    def test_response_and_transport_failures_are_distinct_and_sanitized(self):
        for params, message in ((dict(data=_reply(_KEY)), "Choice validation error"),
                                (dict(data=_KEY.encode()), "Invalid JSON response"),
                                (dict(error=TimeoutError(_KEY)), "timeout"),
                                (dict(error=OSError(_KEY)), "transport error")):
            with self.subTest(message=message):
                code, report = self._invoke(**params)
                self.assertEqual(code, 1)
                self.assertIn(message, report)
                self.assertIn("RESULT: FAIL", report)
