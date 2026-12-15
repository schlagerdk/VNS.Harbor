import ast
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import time
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from contextlib import redirect_stderr
from unittest.mock import MagicMock, Mock, patch

from flask import Flask, jsonify, request


ROOT_DIR = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("keep_alive", ROOT_DIR / "lib/keep_alive.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class KeepAliveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.web = self.root / "www"
        self.units = self.root / "units"
        self.configs = self.root / "configs"
        for path in (self.web, self.units, self.configs):
            path.mkdir()

    def site(self, name, command=None):
        (self.web / name).mkdir()
        if command:
            (self.units / (helper.service_name(name) + ".service")).write_text("ExecStart=" + command)
            (self.configs / (name + ".conf")).write_text(
                "<VirtualHost *:443>\nServerName " + helper.service_name(name) + "\n")

    def test_active_dynamic_sites_receive_direct_requests_and_static_and_stopped_skip(self):
        self.site("æøå.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4001")
        self.site("python.test", "/var/www/python.test/venv/bin/gunicorn --bind 127.0.0.1:4002 app:app")
        self.site("stopped.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4003")
        self.site("html.test")
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=Mock())
        opener.open.return_value.__exit__ = Mock(return_value=False)
        def active(command, **kwargs):
            return Mock(returncode=3 if command[-1] == "stopped.test.service" else 0)
        with patch.object(helper.subprocess, "run", side_effect=active), \
                patch.object(helper.urllib.request, "build_opener", return_value=opener):
            self.assertTrue(helper.warm_sites(self.web, self.units, self.configs))
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual({r.full_url for r in requests},
                         {"http://127.0.0.1:4001/", "http://127.0.0.1:4002/"})
        self.assertIn("xn--5cab8c.test", [r.get_header("Host") for r in requests])
        self.assertTrue(all(r.get_header("X-forwarded-proto") == "https" for r in requests))

    def test_the_listed_windows_sites_are_asked_by_their_binding(self):
        """A Windows server's sites listed on Web Server: each with a binding noted is asked, as an environment elsewhere"""
        import json as _json
        import tempfile as _tempfile
        with _tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            servers = root / "servers.json"
            servers.write_text(_json.dumps({
                "windows-01": {"kind": "windows", "share": "//w/sites", "list_sites": True, "exclude": ["Old"]},
                "windows-02": {"kind": "windows", "share": "//w2/sites"},
                "linux-02": {"host": "10.0.0.2", "user": "root", "port": 22}}))
            web = root / "www"
            (web / "admin.example.com/app").mkdir(parents=True)
            (web / "admin.example.com/app/windows-sites.json").write_text(_json.dumps({
                "windows-01": {"Shop": {"binding": "shop.example.com"}, "Intranet": {"binding": "http://intra.example.com:8080"},
                               "Old": {"binding": "old.example.com"}, "Draft": {"binding": ""}, "Bad": {"binding": "$(id)"}},
                "windows-02": {"Hidden": {"binding": "hidden.example.com"}}}))
            self.assertEqual(helper.windows_urls(web, servers), [
                ("windows/windows-01/Intranet", "http://intra.example.com:8080/"), ("windows/windows-01/Shop", "https://shop.example.com/")])
            # Nothing listed: nothing asked
            self.assertEqual(helper.windows_urls(web, root / "none.json"), [])

    def test_environments_on_other_servers_are_requested_on_their_address(self):
        import tempfile as _tempfile
        with _tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            for site, target, text in (
                    ("dev.test", "production", "PROD_BINDING='live.test'   # c\nPROD_HTTPS=y\n"),
                    ("dev.test", "staging", "PROD_TARGET=windows\nPROD_BINDING='win.test'\nPROD_HTTPS=n\n"),
                    ("dev.test", "local", "PROD_LOCAL_PATH='/var/www/x'\nPROD_BINDING='local.test'\n"),
                    ("dev.test", "bad", "PROD_BINDING='$(rm -rf /)'\n")):
                folder = web / site / "scripts/targets" / target
                folder.mkdir(parents=True)
                (folder / "publish_prod.sh").write_text(text)
            (web / "old.test/scripts").mkdir(parents=True)
            (web / "old.test/scripts/publish_prod.sh").write_text("PROD_BINDING=old.test\n")
            self.assertEqual(sorted(helper.environment_urls(web)), [
                ("dev.test/production", "https://live.test/"), ("dev.test/staging", "http://win.test/"),
                ("old.test/prod", "https://old.test/")])

            class Opener:
                def __init__(self):
                    self.urls = []

                def open(self, request, timeout):
                    self.urls.append(request.full_url)
                    if "win.test" in request.full_url:
                        raise helper.urllib.error.URLError("unreachable")
                    from unittest.mock import MagicMock
                    response = MagicMock()
                    response.__enter__.return_value = response
                    return response

            opener = Opener()
            results = web / "state/environments.json"
            self.assertFalse(helper.warm_environments(web, opener, results))
            self.assertEqual(len(opener.urls), 3, "One failure does not stop the others")
            saved = helper.environment_states(results.parent)
            self.assertEqual({name: value["state"] for name, value in saved.items()},
                             {"dev.test/production": "active", "dev.test/staging": "failed", "old.test/prod": "active"})
            self.assertEqual(saved["dev.test/staging"]["error"], "unreachable")
            with patch.object(helper.time, "time", return_value=time.time() + 3600):
                self.assertEqual(helper.environment_states(results.parent), {}, "An old answer is not shown")

    def test_a_site_that_sends_on_is_judged_by_the_page_it_sends_to(self):
        """A page that only sends on with a meta refresh answers 200; the IIS name it sends to answered 404, unseen"""
        from io import BytesIO
        from unittest.mock import MagicMock

        def page(body):
            response = MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = body
            return response

        def missing(url, code, location=None):
            headers = {"Location": location} if location else {}
            return helper.urllib.error.HTTPError(url, code, "", headers, BytesIO())

        pages = {
            "https://www.example.com/": page(b'<meta http-equiv="refresh" content="0; url=https://iis.example.com">'),
            "https://iis.example.com": missing("https://iis.example.com", 404),
            "https://moved.example.com/": missing("https://moved.example.com/", 301, "/da/"),
            "https://moved.example.com/da/": page(b"<html>fine</html>"),
            "https://login.example.com/": missing("https://login.example.com/", 302, "/umbraco"),
            "https://login.example.com/umbraco": missing("https://login.example.com/umbraco", 401),
        }

        class Opener:
            def open(self, request, timeout):
                answer = pages[request.full_url]
                if isinstance(answer, Exception):
                    raise answer
                return answer

        self.assertEqual(helper.answer(Opener(), "https://www.example.com/"), "HTTP 404 at https://iis.example.com")
        self.assertEqual(helper.answer(Opener(), "https://moved.example.com/"), "")
        self.assertEqual(helper.answer(Opener(), "https://login.example.com/"), "")

    def test_interval_boundary_and_disable(self):
        config = self.root / "settings.json"
        state = self.root / "state"
        helper.save({"enabled": True, "interval_minutes": 5}, config)
        with patch.object(helper, "warm_environments", return_value=True), \
                patch.object(helper, "warm_sites", return_value=True) as warm, \
                patch.object(helper.time, "time", side_effect=[1000, 1299, 1300]):
            self.assertTrue(helper.run(config, state))
            self.assertTrue(helper.run(config, state))
            self.assertEqual(warm.call_count, 1)
            self.assertTrue(helper.run(config, state))
            self.assertEqual(warm.call_count, 2)
            helper.save({"enabled": False, "interval_minutes": 5}, config)
            self.assertTrue(helper.run(config, state))
            self.assertEqual(warm.call_count, 2)

    def test_validation_and_persistent_settings(self):
        config = self.root / "settings.json"
        for value in (0, 1441, True, 1.5, "5"):
            with self.assertRaises(ValueError):
                helper.save({"enabled": True, "interval_minutes": value}, config)
        helper.save({"enabled": False, "interval_minutes": 1440}, config)
        self.assertEqual(helper.load(config), {"enabled": False, "interval_minutes": 1440})

    def test_install_preserves_settings_and_creates_minutely_cron(self):
        config = self.root / "settings.json"
        cron = self.root / "cron"
        helper.save({"enabled": False, "interval_minutes": 10}, config)
        with patch.object(helper, "__file__", "/vns/apache/lib/keep_alive.py"):
            helper.install(config, cron)
        self.assertEqual(helper.load(config)["interval_minutes"], 10)
        self.assertIn('* * * * * root /usr/bin/python3 "/vns/apache/lib/keep_alive.py"', cron.read_text())
        self.assertEqual(cron.stat().st_mode & 0o777, 0o644)

    def test_after_a_reboot_each_site_is_asked_until_it_answers(self):
        """The sites woken as soon as the server is up (harbor-wake.service), each asked again while its app starts:
        not refused, not a 5xx; a redirect or login is an answer. One that never answers is given up on (1.0.294)"""
        self.site("slow.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4001")
        self.site("login.test", "/var/www/login.test/venv/bin/gunicorn --bind 127.0.0.1:4002 app:app")
        self.site("html.test")
        # An environment in its site's folder: its own sandboxed service and Apache configuration, by its name
        (self.units / "production-login.test.service").write_text(
            "RootDirectory=/var/lib/vns-roots/production-login.test\nExecStart=/usr/lib/dotnet/dotnet x.dll --urls http://localhost:4005\n")
        (self.configs / "production-login.test.conf").write_text("<VirtualHost *:80>\nServerName production-login.test\n")
        (self.units / "other.service").write_text("ExecStart=/usr/bin/python3 -m http.server 127.0.0.1:4006\n")
        tries = {}
        now = [0.0]
        lock = threading.Lock()

        def answer(request, timeout=None):
            port = request.full_url.split(":")[2].rstrip("/")
            with lock:
                tries[port] = tries.get(port, 0) + 1
                count = tries[port]
            if port == "4001" and count == 1:
                raise ConnectionRefusedError("starting")
            if port == "4001" and count == 2:
                raise helper.urllib.error.HTTPError(request.full_url, 503, "starting", {}, io.BytesIO())
            if port == "4002":
                raise helper.urllib.error.HTTPError(request.full_url, 302, "login", {}, io.BytesIO())
            if port == "4003":
                raise ConnectionRefusedError("never")
            response = Mock()
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            return response

        def pause(seconds):
            with lock:
                now[0] += seconds
        opener = Mock()
        opener.open.side_effect = answer
        output = io.StringIO()
        with patch("sys.stdout", output):
            self.assertTrue(helper.wake(self.web, self.units, self.configs, config=self.root / "none.json", opener=opener,
                                        clock=lambda: now[0], pause=pause))
        self.assertEqual(tries["4001"], 3)
        self.assertEqual(tries["4002"], 1)
        self.assertNotIn("html.test", output.getvalue())
        self.assertIn("production-login.test: awake after 0s", output.getvalue())
        self.assertEqual(tries.get("4005"), 1)
        self.assertNotIn("4006", tries)
        self.assertIn("slow.test: awake after 2s", output.getvalue())
        # One that never answers is asked until the deadline, then given up on
        dead = helper.urllib.request.Request("http://127.0.0.1:4003/")
        now[0] = 0.0
        self.assertIsNone(helper.wake_one("dead.test", dead, opener, helper.WAKE_FOR, clock=lambda: now[0], pause=pause))
        # Every second from the start to the deadline, both asked
        self.assertEqual(tries["4003"], helper.WAKE_FOR // helper.WAKE_EVERY + 1)

    def test_one_site_or_environment_is_woken_after_its_publish(self):
        self.site("one.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4001")
        self.site("two.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4002")
        (self.units / "staging-one.test.service").write_text(
            "RootDirectory=/var/lib/vns-roots/staging-one.test\nExecStart=/usr/lib/dotnet/dotnet x.dll --urls http://localhost:4005\n")
        (self.configs / "staging-one.test.conf").write_text("<VirtualHost *:80>\nServerName staging-one.test\n")
        for name, port in (("one.test", "4001"), ("staging-one.test", "4005")):
            with self.subTest(name=name), patch("sys.stdout", io.StringIO()):
                opener = MagicMock()
                self.assertTrue(helper.wake(self.web, self.units, self.configs, config=self.root / "none.json", opener=opener, only=name))
                self.assertEqual([call.args[0].full_url for call in opener.open.call_args_list], [f"http://127.0.0.1:{port}/"])

    def test_the_sites_are_not_woken_while_keep_alive_is_off(self):
        config = self.root / "settings.json"
        helper.save({"enabled": False, "interval_minutes": 5}, config)
        self.site("app.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:4001")
        opener = Mock()
        with patch("sys.stdout", io.StringIO()):
            self.assertTrue(helper.wake(self.web, self.units, self.configs, config=config, opener=opener))
        opener.open.assert_not_called()

    def test_the_wake_service_starts_with_the_server_without_holding_up_its_boot(self):
        unit = self.root / "harbor-wake.service"
        asked = []
        helper.install_wake("/opt/harbor/current/lib/keep_alive.py", unit, run=lambda command, **kwargs: asked.append(command))
        text = unit.read_text()
        self.assertIn("ExecStart=/usr/bin/python3 /opt/harbor/current/lib/keep_alive.py --wake", text)
        self.assertIn("Type=exec", text)
        self.assertIn("WantedBy=multi-user.target", text)
        self.assertEqual(asked, [["systemctl", "daemon-reload"], ["systemctl", "enable", "harbor-wake.service"]])
        # Again unchanged: only enabled, no reload
        asked.clear()
        helper.install_wake("/opt/harbor/current/lib/keep_alive.py", unit, run=lambda command, **kwargs: asked.append(command))
        self.assertEqual(asked, [["systemctl", "enable", "harbor-wake.service"]])

    def test_ambiguous_port_is_reported_not_silently_skipped(self):
        self.site("broken.test", "/usr/lib/dotnet/dotnet app.dll")
        output = io.StringIO()
        with patch.object(helper.subprocess, "run", return_value=Mock(returncode=0)), redirect_stderr(output):
            self.assertFalse(helper.warm_sites(self.web, self.units, self.configs))
        self.assertIn("no unambiguous loopback HTTP port", output.getvalue())

    def test_redirects_are_not_followed_externally(self):
        self.assertIsNone(helper.NoRedirect().redirect_request(None, None, 301, "", {},
                                                               "https://external.test"))

    def test_real_http_request_reaches_application_with_binding(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                received.append((self.path, self.headers["Host"], self.headers["X-Forwarded-Proto"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"OK")

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.site("real.test", "/usr/lib/dotnet/dotnet app.dll --urls http://127.0.0.1:" +
                      str(server.server_port))
            with patch.object(helper.subprocess, "run", return_value=Mock(returncode=0)):
                self.assertTrue(helper.warm_sites(self.web, self.units, self.configs))
            self.assertEqual(received, [("/", "real.test", "https")])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_settings_api_reads_saves_and_rejects_invalid_interval(self):
        app = Flask(__name__)
        config = self.root / "settings.json"
        helper.save(helper.DEFAULTS, config)
        source = (ROOT_DIR / "admin/app.py").read_text()
        node = next(n for n in ast.parse(source).body
                    if isinstance(n, ast.FunctionDef) and n.name == "api_keep_alive")
        api_helper = Mock(load=lambda: helper.load(config),
                          save=lambda data: helper.save(data, config), validate=helper.validate)
        api_helper.report.load_mail.return_value = {}
        api_helper.report.default_recipients.return_value = ["ops@example.com"]
        api_helper.STATE = self.root / "state"
        ns = {"app": app, "request": request, "jsonify": jsonify, "os": os, "require_admin": lambda: None,
              "is_admin": lambda: True, "audit": lambda message: None, "_keep_alive_module": api_helper,
              "error": lambda message, status: (jsonify(error=message), status)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "keep alive api", "exec"), ns)
        client = app.test_client()
        self.assertEqual(client.get("/api/keep-alive").json["interval_minutes"], 5)
        # Who the report goes to where it names no one, for General's line
        self.assertEqual(client.get("/api/keep-alive").json["mail_to"], ["ops@example.com"])
        response = client.put("/api/keep-alive", json={"enabled": False, "interval_minutes": 7})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(helper.load(config), {"enabled": False, "interval_minutes": 7})
        self.assertEqual(client.put("/api/keep-alive", json={"enabled": True, "interval_minutes": 0}).status_code, 400)
