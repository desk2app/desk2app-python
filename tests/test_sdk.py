"""Run: python -m unittest. With D2A_TEST_URL, D2A_TEST_KEY (web app) and D2A_TEST_SYSTEM_KEY set, also against a real (local) API."""
import hashlib, hmac, json, os, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from desk2app import Desk2App, Desk2AppError, verify_webhook


class Fake(BaseHTTPRequestHandler):
    seen = []
    polls = 0

    def _go(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        Fake.seen.append((self.command, self.path, body, self.headers.get("authorization")))
        status, out = 200, {"ok": True}
        if self.path == "/v1/approvals/slow":
            Fake.polls += 1
            out = {"status": "decided", "decision": "approve"} if Fake.polls >= 3 else {"status": "pending", "decision": None}
        elif self.path == "/v1/approvals/never":
            out = {"status": "pending", "decision": None}
        elif self.path.startswith("/v1/approvals?"):
            out = {"approvals": [{"id": "a"}]}
        elif body and body.get("title") == "bad":
            status, out = 400, {"error": {"code": "invalid_deep_link", "message": "Nope", "details": [1]}}
        elif body and body.get("title") == "gateway":
            self.send_response(502); self.end_headers(); self.wfile.write(b"<html>bad gateway</html>"); return
        self.send_response(status); self.send_header("content-type", "application/json"); self.end_headers(); self.wfile.write(json.dumps(out).encode())

    do_GET = do_POST = _go

    def log_message(self, *a):
        pass


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.d = Desk2App("d2a_proj_test", f"http://127.0.0.1:{cls.srv.server_port}/")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def test_send_leaves_out_empty_fields(self):
        self.d.notifications.send("Hi", user_id="42", deep_link="/x")
        self.assertEqual(Fake.seen[-1], ("POST", "/v1/notifications", {"title": "Hi", "userId": "42", "deepLink": "/x"}, "Bearer d2a_proj_test"))

    def test_approval_keeps_false(self):
        self.d.approvals.request("Ok?", require_biometric=False, expires_in=60)
        self.assertEqual(Fake.seen[-1][2], {"title": "Ok?", "expiresIn": 60, "requireBiometric": False})

    def test_list_query_and_id_escaping(self):
        self.assertEqual(self.d.approvals.list(status="decided", limit=5), [{"id": "a"}])
        self.assertEqual(Fake.seen[-1][1], "/v1/approvals?status=decided&limit=5")
        self.d.notifications.get("../x")
        self.assertEqual(Fake.seen[-1][1], "/v1/notifications/..%2Fx")

    def test_wait(self):
        self.assertEqual(self.d.approvals.wait("slow", interval=0.01)["decision"], "approve")
        with self.assertRaises(TimeoutError):
            self.d.approvals.wait("never", timeout=0.05, interval=0.02)

    def test_errors(self):
        with self.assertRaises(Desk2AppError) as c:
            self.d.notifications.send("bad")
        self.assertEqual((c.exception.status, c.exception.code, str(c.exception), c.exception.details), (400, "invalid_deep_link", "Nope", [1]))
        with self.assertRaises(Desk2AppError) as c:
            self.d.notifications.send("gateway")
        self.assertEqual((c.exception.status, c.exception.code), (502, "http_error"))

    def test_key_required(self):
        old = os.environ.pop("DESK2APP_API_KEY", None)
        try:
            with self.assertRaises(ValueError):
                Desk2App()
        finally:
            if old: os.environ["DESK2APP_API_KEY"] = old


class Webhook(unittest.TestCase):
    raw = '{"type":"approval.decided","data":{"decision":"approve","title":"café"}}'.encode()

    def sig(self, t=1000, secret="s"):
        return f"t={t},v1=" + hmac.new(secret.encode(), f"{t}.".encode() + self.raw, hashlib.sha256).hexdigest()

    def test_valid(self):
        self.assertEqual(verify_webhook(self.raw, self.sig(), "s", now=1010)["data"]["decision"], "approve")
        self.assertEqual(verify_webhook(self.raw.decode(), self.sig(), "s", now=1010)["type"], "approval.decided")

    def test_invalid(self):
        for header, now, code in [(None, 1000, "missing_signature"), ("", 1000, "missing_signature"), ("x", 1000, "bad_signature"), ("t=a,v1=b", 1000, "bad_signature"),
                                  (self.sig(secret="other"), 1000, "bad_signature"), (self.sig(), 1400, "stale_signature"), ("t=1000,v1=é", 1000, "bad_signature")]:
            with self.assertRaises(Desk2AppError) as c:
                verify_webhook(self.raw, header, "s", now=now)
            self.assertEqual(c.exception.code, code, header)


@unittest.skipUnless(os.environ.get("D2A_TEST_URL"), "no local API")
class Live(unittest.TestCase):
    def test_roundtrip(self):
        d = Desk2App(os.environ["D2A_TEST_KEY"], os.environ["D2A_TEST_URL"])
        link = d.pairing.create("py-test", display_name="Py")
        self.assertRegex(link["code"], r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
        r = d.notifications.send("Test", user_id="nobody-here", deep_link="/leads/1")
        self.assertEqual(r["status"], "no_recipients")
        self.assertIsInstance(d.connections.list(), list)
        a = d.approvals.request("Ok?", user_id="nobody-here")
        self.assertIn(d.approvals.get(a["id"])["status"], ("pending", "expired"))
        self.assertTrue(any(x["id"] == a["id"] for x in d.approvals.list(user_id="nobody-here")))
        self.assertEqual(d.connections.revoke("nobody-here")["revoked"], 0)
        with self.assertRaises(Desk2AppError) as c:
            d.notifications.send("x", user_id="u", deep_link="https://evil.example.com/")
        self.assertEqual(c.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
