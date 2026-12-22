"""Publish from a machine without SSH: a user's publish token, and POST /api/publish/<site> streaming the publish"""
import ast
import glob
import importlib.util
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from flask import Flask, Response, abort, g, jsonify, request, stream_with_context

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT_DIR / "lib" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tokens = load("publish_tokens")
access = load("access")
# The harbor command, played: what it was given, the build it read, and the exit code asked for
FAKE_HARBOR = '''import sys
data = sys.stdin.buffer.read()
print("args " + " ".join(sys.argv[1:]))
print("read %d bytes" % len(data))
sys.exit(int(open(sys.argv[0] + ".exit").read()))
'''


class PublishTokenTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "secrets/publish-tokens.json"

    def test_a_token_is_shown_once_kept_as_a_hash_and_ends_the_one_before(self):
        first = tokens.make("u1", self.path)
        self.assertTrue(first.startswith("hpt_"))
        self.assertNotIn(first, self.path.read_text(), "only its fingerprint")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(tokens.user_for(f"Bearer {first}", self.path), "u1")
        self.assertTrue(tokens.info("u1", self.path)["used"], "when it was last used")
        second = tokens.make("u1", self.path)
        self.assertIsNone(tokens.user_for(f"Bearer {first}", self.path), "a new one ends the one before")
        self.assertEqual(tokens.user_for(f"Bearer {second}", self.path), "u1")
        for header in ("", "Bearer ", f"Basic {second}", "Bearer hpt_wrong", second):
            self.assertIsNone(tokens.user_for(header, self.path), header)
        tokens.remove("u1", self.path)
        self.assertEqual(tokens.info("u1", self.path), {"exists": False})
        self.assertIsNone(tokens.user_for(f"Bearer {second}", self.path))


class PublishApiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "publish-tokens.json"
        (self.root / "www/shop.dk").mkdir(parents=True)
        (self.root / "www/built.dk").mkdir(parents=True)
        (self.root / "www/built.dk/Built.csproj").write_text("<Project/>")
        self.harbor = self.root / "harbor.py"
        self.harbor.write_text(FAKE_HARBOR)
        self.exit(0)
        config = {"user": "root", "users": [
            {"id": "u1", "username": "dev", "name": "Dev", "role": "user", "web": True,
             "sites": {"shop.dk": {"envs": ["main"], "actions": ["publish"]}}},
            {"id": "u2", "username": "viewer", "role": "user", "web": True, "sites": {"shop.dk": {"envs": ["main"], "actions": []}}}]}
        source = APP.read_text()
        wanted = {"protect", "publish_target", "publish_api_info", "publish_api", "api_publish_token"}
        nodes = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        app = Flask(__name__)
        bound = SimpleNamespace(**{name: (lambda function: lambda *args: function(*args, self.path))(getattr(tokens, name))
                                   for name in ("make", "info", "remove", "user_for")})
        self.ns = dict(login_locked=lambda ip: False, client_ip=lambda: "192.0.2.1", never_blocked=lambda ip: True, app=app, Response=Response, stream_with_context=stream_with_context, request=request, jsonify=jsonify,
                       abort=abort, g=g, os=os, re=re, glob=glob, tempfile=tempfile, subprocess=subprocess, access=access,
                       cfg=config, _publish_tokens=bound, WEB_ROOT=str(self.root / "www"), ADMIN_SITE="admin.test",
                       NAME_RE=re.compile(r"^[a-z0-9.-]+$"), site_arg=lambda data: data["site"], managed_by=lambda site: None,
                       HARBOR_COMMAND=str(self.harbor), me=lambda: access.find(config, "u1"), PUBLISH_UPLOADS=str(self.root / "incoming"),
                       # The rest of protect(): a logged-in session, its CSRF token "t"
                       hmac=__import__("hmac"), session={"csrf": "t"}, urlparse=__import__("urllib.parse").parse.urlparse,
                       redirect=lambda path: ("", 302), session_user=lambda: access.find(config, "u1"), harbor_token_site=lambda header: None, AI_CLAUDE_PREFIX="/api/ai/claude/")
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "publish api", "exec"), self.ns)
        self.client = app.test_client()

    def exit(self, code):
        Path(str(self.harbor) + ".exit").write_text(str(code))

    def test_the_token_endpoint_makes_shows_once_and_removes(self):
        csrf = {"X-CSRF-Token": "t"}
        made = self.client.post("/api/publish-token", headers=csrf).json
        self.assertTrue(made["token"].startswith("hpt_") and made["exists"])
        self.assertNotIn("token", self.client.get("/api/publish-token").json, "shown only when it is made")
        self.assertEqual(self.client.post("/api/publish-token").status_code, 403, "a session's own CSRF token, as everywhere")
        self.assertEqual(self.client.delete("/api/publish-token", headers=csrf).json, {"exists": False})

    def test_a_publish_with_a_token_streams_the_output_and_ends_with_its_result(self):
        token = tokens.make("u1", self.path)
        headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.client.get("/api/publish/shop.dk/info", headers=headers).json, {"architecture": os.uname().machine})
        self.assertEqual(self.client.get("/api/publish/shop.dk/info").status_code, 401, "no token")
        self.assertEqual(self.client.get("/api/publish/shop.dk/info", headers={"Authorization": "Bearer hpt_x"}).status_code, 401)
        self.assertEqual(self.client.get("/api/publish/built.dk/info", headers=headers).status_code, 403, "not a site of theirs")
        self.assertEqual(self.client.get("/api/publish/nowhere.dk/info", headers=headers).status_code, 404, "made in Harbor first")
        response = self.client.post("/api/publish/shop.dk?commit=abc1234&dirty=y&keep=/wwwroot/", data=b"tar bytes", headers=headers)
        text = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200, text)
        self.assertIn("args site receive-build shop.dk --stdin --by Dev (publish token) --commit abc1234 --dirty y --keep=/wwwroot/ --scripts-pending", text,
                      "a user's scripts are not made root's: they wait for an administrator")
        self.assertIn("read 9 bytes", text)
        self.assertEqual(list((self.root / "incoming").glob(".shop.dk-upload-*")), [], "the upload is gone afterwards")
        self.assertEqual(text.splitlines()[-1], "Harbor: OK")
        self.exit(3)
        text = self.client.post("/api/publish/shop.dk", data=b"x", headers=headers).get_data(as_text=True)
        self.assertEqual(text.splitlines()[-1], "Harbor: FAILED (exit 3)", "the script on the machine fails on it")
        self.assertEqual(self.client.post("/api/publish/shop.dk?commit=$(id)", data=b"x", headers=headers).status_code, 400)
        viewer = tokens.make("u2", self.path)
        self.assertEqual(self.client.post("/api/publish/shop.dk", data=b"x", headers={"Authorization": f"Bearer {viewer}"}).status_code, 403,
                         "a user who may not publish it")


if __name__ == "__main__":
    unittest.main()


class LoginCsrfTests(unittest.TestCase):
    """A sign-in page left open past the session's idle timeout still signs in; a form from another site does not"""

    def setUp(self):
        source = APP.read_text()
        nodes = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name in ("protect", "csrf_token")]
        app = Flask(__name__)
        app.secret_key = "test"
        from flask import session
        self.ns = dict(login_locked=lambda ip: False, client_ip=lambda: "192.0.2.1", never_blocked=lambda ip: True, app=app, request=request, jsonify=jsonify, g=g, hmac=__import__("hmac"), secrets=__import__("secrets"),
                       session=session, urlparse=__import__("urllib.parse").parse.urlparse, access=access, cfg={},
                       redirect=lambda path: ("redirect " + path, 302), session_user=lambda: None, harbor_token_site=lambda header: None,
                       render_template=lambda name, **values: f"{name}: {values['error']}", sign_in_page=lambda: {"forgot": False}, AI_CLAUDE_PREFIX="/api/ai/claude/")
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "protect", "exec"), self.ns)
        app.add_url_rule("/login", "login", lambda: "signed in", methods=["GET", "POST"])
        app.add_url_rule("/logout", "logout", lambda: "signed out", methods=["POST"])
        app.add_url_rule("/forgot", "forgot", lambda: "link mailed", methods=["GET", "POST"])
        app.add_url_rule("/reset", "reset", lambda: "password set", methods=["GET", "POST"])
        app.add_url_rule("/api/sites", "sites", lambda: "sites", methods=["POST"])
        app.add_url_rule("/login/passkey/options", "passkey_options", lambda: "options", methods=["POST"])
        app.add_url_rule("/login/passkey", "passkey", lambda: "passkey signed in", methods=["POST"])
        app.add_url_rule("/login/second", "second", lambda: "second step", methods=["POST"])
        self.client = app.test_client()

    def test_a_stale_sign_in_page_from_this_site_signs_in(self):
        sent = self.client.post("/login", data={"csrf": "old"}, headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(sent.get_data(as_text=True), "signed in")

    def test_a_passkey_from_a_stale_sign_in_page_of_this_site_signs_in(self):
        """It said the sign-in page had expired and asked for a reload: the page's passkey call had an old token"""
        for path, said in (("/login/passkey/options", "options"), ("/login/passkey", "passkey signed in")):
            sent = self.client.post(path, json={}, headers={"X-CSRF-Token": "old", "Sec-Fetch-Site": "same-origin"})
            self.assertEqual(sent.get_data(as_text=True), said)
        # From elsewhere, or the second step without the session it was given: the sign-in starts again
        self.assertEqual(self.client.post("/login/passkey", json={}, headers={"X-CSRF-Token": "old", "Sec-Fetch-Site": "cross-site"}).status_code, 401)
        self.assertEqual(self.client.post("/login/second", data={"csrf": "old"}, headers={"Sec-Fetch-Site": "same-origin"}).get_data(as_text=True), "redirect /login")

    def test_a_sign_in_from_another_site_gets_a_fresh_page(self):
        for site in ("cross-site", "same-site", None):
            sent = self.client.post("/login", data={"csrf": "old"}, headers={"Sec-Fetch-Site": site} if site else {})
            self.assertEqual(sent.status_code, 400)
            self.assertEqual(sent.get_data(as_text=True), "login.html: The sign-in page had expired. Sign in again.")

    def test_forgot_password_and_its_link_are_kept_as_the_sign_in_is(self):
        # Open without a session, and a stale form from this site goes on; from another, a fresh page
        self.assertEqual(self.client.get("/forgot").get_data(as_text=True), "link mailed")
        self.assertEqual(self.client.post("/reset", data={"csrf": "old"}, headers={"Sec-Fetch-Site": "same-origin"}).get_data(as_text=True), "password set")
        for path in ("/forgot", "/reset"):
            sent = self.client.post(path, data={"csrf": "old"}, headers={"Sec-Fetch-Site": "cross-site"})
            self.assertEqual(sent.status_code, 400)

    def test_an_expired_session_is_sent_to_sign_in(self):
        self.assertEqual(self.client.post("/api/sites", headers={"X-CSRF-Token": "old"}).status_code, 401)
        self.assertEqual(self.client.post("/logout", data={"csrf": "old"}).get_data(as_text=True), "redirect /login")

    def test_a_wrong_token_in_a_live_session_is_refused(self):
        with self.client.session_transaction() as stored:
            stored["csrf"] = "t"
        refused = self.client.post("/api/sites", headers={"X-CSRF-Token": "old"})
        self.assertEqual((refused.status_code, refused.json), (403, {"error": "Invalid CSRF token"}))
