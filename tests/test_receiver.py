import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import receiver  # noqa: E402

SECRET = "test-secret"


def valid_payload(**overrides):
    payload = {
        "secret": SECRET,
        "ticker": "HKEX:100",
        "side": "buy",
        "bar_time": "1766620800000",
        "fib_1272": "12.72",
        "fib_1618": "16.18",
    }
    payload.update(overrides)
    return payload


class ReceiverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log_path = os.path.join(self.tmp.name, "signals.jsonl")
        self.server = self.start_server()

    def start_server(self):
        server = receiver.build_server(
            "127.0.0.1", 0, SECRET, ["HKEX:100"], self.log_path
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join()

        self.addCleanup(stop)
        return server

    def post(self, body, server=None, path="/webhook"):
        server = server or self.server
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}{path}",
            data=body,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def logged(self):
        if not os.path.exists(self.log_path):
            return []
        with open(self.log_path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_valid_signal_is_logged_as_dry_run_without_secret(self):
        status, body = self.post(valid_payload())

        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "logged")
        (entry,) = self.logged()
        self.assertEqual(entry["ticker"], "HKEX:100")
        self.assertEqual(entry["side"], "buy")
        self.assertEqual(entry["bar_time"], 1766620800000)
        self.assertEqual(entry["fib_1272"], 12.72)
        self.assertEqual(entry["fib_1618"], 16.18)
        self.assertIs(entry["dry_run"], True)
        self.assertNotIn("secret", entry)

    def test_wrong_or_missing_secret_is_rejected(self):
        for payload in (valid_payload(secret="wrong"), valid_payload(secret=None)):
            status, _ = self.post(payload)
            self.assertEqual(status, 401)
        self.assertEqual(self.logged(), [])

    def test_invalid_signals_are_rejected(self):
        cases = [
            valid_payload(ticker="HKEX:700"),
            valid_payload(side="hold"),
            valid_payload(bar_time="yesterday"),
            valid_payload(fib_1272="abc"),
            valid_payload(fib_1618="NaN"),
            b"not json",
        ]
        for case in cases:
            status, _ = self.post(case)
            self.assertEqual(status, 400, case)
        self.assertEqual(self.logged(), [])

    def test_duplicate_is_ignored_but_other_side_or_bar_is_logged(self):
        self.post(valid_payload())
        status, body = self.post(valid_payload())
        self.assertEqual((status, body["status"]), (200, "duplicate"))

        self.post(valid_payload(side="sell"))
        self.post(valid_payload(bar_time="1766624400000"))
        self.assertEqual(len(self.logged()), 3)

    def test_duplicates_are_remembered_across_restart(self):
        self.post(valid_payload())
        restarted = self.start_server()

        _, body = self.post(valid_payload(), server=restarted)

        self.assertEqual(body["status"], "duplicate")
        self.assertEqual(len(self.logged()), 1)

    def test_oversized_body_and_unknown_path_are_rejected(self):
        status, _ = self.post(valid_payload(padding="x" * receiver.MAX_BODY_BYTES))
        self.assertEqual(status, 413)
        status, _ = self.post(valid_payload(), path="/other")
        self.assertEqual(status, 404)
        self.assertEqual(self.logged(), [])

    def test_server_refuses_to_start_without_secret(self):
        with self.assertRaises(ValueError):
            receiver.build_server("127.0.0.1", 0, "", ["HKEX:100"], self.log_path)


if __name__ == "__main__":
    unittest.main()
