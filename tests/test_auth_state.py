import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from fastapi import HTTPException

from backend import server


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


def login_response(*, valid: bool):
    if valid:
        return {
            "code": 0,
            "req_0": {
                "code": 0,
                "data": {"errMsg": "OK", "info": {"nick": "masked"}},
            },
        }
    return {"code": 0, "req_0": {"code": 1000, "data": {}}}


class AuthStateTests(unittest.TestCase):
    def setUp(self):
        # A developer's real login may be exported while running the suite.
        # Keep every cookie-file test isolated from that process environment.
        self.cookie_env = patch.dict(server.os.environ, {"QQ_MUSIC_COOKIES": ""})
        self.cookie_env.start()
        server.reset_auth_validation()

    def tearDown(self):
        server.reset_auth_validation()
        self.cookie_env.stop()

    def test_official_probe_distinguishes_valid_and_expired_sessions(self):
        with patch.object(server.requests, "post") as post:
            post.side_effect = [
                FakeResponse(login_response(valid=True)),
                FakeResponse(login_response(valid=False)),
            ]

            self.assertTrue(server.probe_qq_session("qm_keyst=valid; wxuin=123"))
            self.assertFalse(server.probe_qq_session("qm_keyst=expired; wxuin=123"))

        self.assertEqual(post.call_count, 2)
        self.assertEqual(post.call_args_list[0].kwargs["cookies"]["wxuin"], "123")

    def test_expired_cookie_is_deleted_and_status_reports_expired(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "qq_cookies.txt"
            cookie_file.write_text("qm_keyst=expired; wxuin=123")

            with (
                patch.object(server, "COOKIES_FILE", cookie_file),
                patch.object(server, "probe_qq_session", return_value=False),
                patch.object(server, "reset_music_client") as reset_client,
                patch.object(server, "device_info", return_value={"mounted": False}),
            ):
                status = server.api_status()

            self.assertFalse(status["vip"])
            self.assertEqual(status["authState"], "expired")
            self.assertFalse(cookie_file.exists())
            reset_client.assert_called_once_with()

    def test_network_failure_preserves_cookie_and_reports_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "qq_cookies.txt"
            cookie_file.write_text("qm_keyst=saved; wxuin=123")

            with (
                patch.object(server, "COOKIES_FILE", cookie_file),
                patch.object(server, "probe_qq_session", side_effect=requests.Timeout("offline")),
                patch.object(server, "reset_music_client") as reset_client,
                patch.object(server, "device_info", return_value={"mounted": False}),
            ):
                status = server.api_status()

            self.assertTrue(status["vip"])
            self.assertEqual(status["authState"], "unknown")
            self.assertTrue(cookie_file.exists())
            reset_client.assert_not_called()

    def test_background_status_uses_cached_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "qq_cookies.txt"
            cookie_file.write_text("qm_keyst=valid; wxuin=123")

            with (
                patch.object(server, "COOKIES_FILE", cookie_file),
                patch.object(server, "probe_qq_session", return_value=True) as probe,
                patch.object(server, "device_info", return_value={"mounted": False}),
            ):
                first = server.api_status()
                second = server.api_status()

            self.assertEqual(first["authState"], "valid")
            self.assertEqual(second["authState"], "valid")
            probe.assert_called_once_with("qm_keyst=valid; wxuin=123")

    def test_user_action_force_rechecks_and_rejects_expired_session(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "qq_cookies.txt"
            cookie_file.write_text("qm_keyst=valid; wxuin=123")

            with patch.object(server, "COOKIES_FILE", cookie_file):
                with patch.object(server, "probe_qq_session", return_value=True):
                    self.assertEqual(server.qq_session_status(), (True, "valid"))

                with (
                    patch.object(server, "probe_qq_session", return_value=False),
                    patch.object(server, "get_client") as get_client,
                    self.assertRaises(HTTPException) as raised,
                ):
                    server.api_search("anything")

            self.assertEqual(raised.exception.status_code, 401)
            self.assertIn("已过期", raised.exception.detail)
            get_client.assert_not_called()

    def test_login_rejects_marker_cookies_that_are_not_a_live_session(self):
        with tempfile.TemporaryDirectory() as directory:
            cookie_file = Path(directory) / "qq_cookies.txt"

            with (
                patch.object(server, "COOKIES_FILE", cookie_file),
                patch.object(server, "probe_qq_session", return_value=False),
                patch.object(server, "reset_music_client"),
                self.assertRaises(HTTPException) as raised,
            ):
                server.api_login(server.LoginRequest(cookies="qm_keyst=stale; wxuin=123"))

            self.assertEqual(raised.exception.status_code, 401)
            self.assertFalse(cookie_file.exists())


if __name__ == "__main__":
    unittest.main()
