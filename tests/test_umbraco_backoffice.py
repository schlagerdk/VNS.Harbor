"""The VNS.Harbor package's connection and the backoffice login link (phase 9a)"""
import base64
import hashlib
import hmac
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.cli import main  # noqa: E402
from harbor.core.system import RecordingSystem, Result  # noqa: E402
from harbor.umbraco import backoffice  # noqa: E402

PROJECT = '<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup><PackageReference Include="VNS.Harbor" Version="17.0.0" /></ItemGroup></Project>\n'


def decode(part):
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


class BackofficeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        site = self.root / "var/www/shop.dk"
        (site / "_publish").mkdir(parents=True)
        (site / "Shop.csproj").write_text(PROJECT)
        (site / "_publish/VNS.Harbor.dll").write_text("")
        for path in ("etc/systemd/system", "etc/apache2/sites-available"):
            (self.root / path).mkdir(parents=True)
        (self.root / "etc/systemd/system/shop.dk.service").write_text("[Service]\nWorkingDirectory=/var/www/shop.dk/_publish\n")
        (self.root / "etc/apache2/sites-available/shop.dk.conf").write_text("<VirtualHost *:443>\n  ServerName shop.dk\n  SSLEngine On\n</VirtualHost>\n")
        self.system = RecordingSystem(root=self.root)

    def run_harbor(self, *argv):
        self.system = RecordingSystem(root=self.root)
        self.assertEqual(main(list(argv), self.system), 0, self.system.said)
        return self.system.said

    def test_the_site_is_connected_where_it_runs(self):
        self.run_harbor("site", "connect", "shop.dk", "--harbor-url", "https://admin.example.test")
        connection = self.root / "var/www/shop.dk/_publish/vns-harbor.json"
        data = json.loads(connection.read_text())
        self.assertEqual((data["harbor"], data["site"], data["environment"]), ("https://admin.example.test", "shop.dk", "main"))
        self.assertEqual(len(data["token"]), 64)
        self.assertEqual(stat.S_IMODE(connection.stat().st_mode), 0o640)
        self.assertIn(f"chown root:www-data {connection}", self.system.commands)
        secret = self.root / "etc/harbor/secrets/sites/shop.dk/connection/main.json"
        self.assertEqual(json.loads(secret.read_text())["login_key"], data["loginKey"])
        self.assertEqual(stat.S_IMODE(secret.stat().st_mode), 0o600)
        # Connected again: the same keys, and the address stays when it is not given
        self.run_harbor("site", "connect", "shop.dk")
        again = json.loads(connection.read_text())
        self.assertEqual((again["token"], again["harbor"]), (data["token"], "https://admin.example.test"))
        # The state sync never takes the connection's secrets away
        self.run_harbor("state", "sync", "shop.dk")
        self.assertTrue(secret.is_file())

    def test_a_site_is_never_told_to_ask_harbor_at_this_servers_inside_address(self):
        """Saved from a Harbor Master, the admin is asked at 127.0.0.1: an environment on another server then asked the
        Harbor there, which did not know it (Harbor cannot be reached)"""
        connection = self.root / "var/www/shop.dk/_publish/vns-harbor.json"
        harbor = lambda: json.loads(connection.read_text())["harbor"]
        with mock.patch("harbor.umbraco.backoffice.admin_url", return_value="https://admin.example.test"):
            for inside in ("http://127.0.0.1:4000", "http://localhost:4000", "http://[::1]:4000"):
                backoffice.connect(self.system, "shop.dk", harbor_url=inside)
                self.assertEqual(harbor(), "https://admin.example.test")
            # The address it has is kept, and one written before this is put right by the Backend button
            backoffice.connect(self.system, "shop.dk", harbor_url="https://other.example.test")
            backoffice.connect(self.system, "shop.dk", harbor_url="http://127.0.0.1:4000")
            self.assertEqual(harbor(), "https://other.example.test")
            data = json.loads(connection.read_text())
            connection.write_text(json.dumps({**data, "harbor": "http://127.0.0.1:4000"}))
            backoffice.set_backoffice_user(self.system, "shop.dk", "anna@example.test")
            backoffice.login_link(self.system, "shop.dk")
            self.assertEqual(harbor(), "https://admin.example.test")

    def test_a_copied_connection_is_made_this_servers(self):
        """A copy's vns-harbor.json came with its files, naming another Harbor: --here writes this server's, by its name,
        and restarts it (the package reads it as it starts)"""
        connection = self.root / "var/www/shop.dk/_publish/vns-harbor.json"
        connection.write_text(json.dumps({"harbor": "https://admin.other.example.test", "site": "original.dk", "environment": "main",
                                          "token": "0" * 64, "loginKey": "0" * 64}))
        with mock.patch("harbor.umbraco.backoffice.admin_url", return_value="https://admin.example.test"):
            self.run_harbor("site", "connect", "shop.dk", "--here")
        data = json.loads(connection.read_text())
        self.assertEqual((data["harbor"], data["site"]), ("https://admin.example.test", "shop.dk"))
        self.assertNotEqual(data["token"], "0" * 64)
        self.assertIn("systemctl try-restart shop.dk.service", self.system.commands)

    def test_harbors_address_is_the_admin_sites_wherever_its_code_runs(self):
        """Found by its login (config.json), with its code in the release (Harbor) as well as in its folder (VNS 1.x):
        an environment connected after the admin moved to the release got an empty address"""
        admin = self.root / "var/www/admin.example.test"
        (admin / "app").mkdir(parents=True)
        (admin / "app/config.json").write_text('{"secret_key": "k"}')
        (self.root / "etc/systemd/system/admin.example.test.service").write_text(
            "[Service]\nWorkingDirectory=/opt/harbor/current/admin\nEnvironment=HARBOR_ADMIN_DATA=/var/www/admin.example.test/app\n")
        (self.root / "etc/apache2/sites-available/admin.example.test.conf").write_text(
            "<VirtualHost *:443>\n  ServerName admin.example.test\n  SSLEngine On\n</VirtualHost>\n")
        from unittest import mock
        with mock.patch.dict("os.environ", {"VNS_WEB_ROOT": "/var/www"}):
            self.run_harbor("site", "connect", "shop.dk")
        data = json.loads((self.root / "var/www/shop.dk/_publish/vns-harbor.json").read_text())
        self.assertEqual(data["harbor"], "https://admin.example.test")

    def test_a_link_is_signed_once_for_the_chosen_user(self):
        with self.assertRaises(Exception):
            backoffice.login_link(self.system, "shop.dk")
        self.run_harbor("site", "backoffice-user", "shop.dk", "editor@shop.dk")
        link = backoffice.login_link(self.system, "shop.dk", who="martin", now=1_000_000)
        self.assertTrue(link.startswith("https://shop.dk/umbraco/vns-harbor/login?token="))
        payload, signature = link.split("token=", 1)[1].split(".")
        key = json.loads((self.root / "etc/harbor/secrets/sites/shop.dk/connection/main.json").read_text())["login_key"]
        self.assertEqual(decode(signature), hmac.new(key.encode(), payload.encode(), hashlib.sha256).digest())
        token = json.loads(decode(payload))
        self.assertEqual((token["site"], token["environment"], token["user"], token["exp"]), ("shop.dk", "main", "editor@shop.dk", 1_000_060))
        self.assertGreaterEqual(len(token["nonce"]), 16)
        self.assertNotEqual(token["nonce"], json.loads(decode(backoffice.login_link(self.system, "shop.dk").split("token=")[1].split(".")[0]))["nonce"])
        log = (self.root / "var/lib/harbor/sites/shop.dk/backoffice-logins.log").read_text().splitlines()
        self.assertEqual(json.loads(log[0])["who"], "martin")

    def test_an_environment_uses_the_sites_user_and_is_connected_when_a_link_is_made(self):
        self.run_harbor("site", "backoffice-user", "shop.dk", "editor@shop.dk")
        target = self.root / "var/www/shop.dk/scripts/targets/test"
        target.mkdir(parents=True)
        (target / "publish_prod.sh").write_text("PROD_LOCAL_PATH='/var/www/shop.dk/_test'\nPROD_FOLDER='test.shop.dk'\nPROD_BINDING='test.shop.dk'\nPROD_HTTPS=n\n")
        # Published before the package was added: no link, the Backend button opens the login
        with self.assertRaises(Exception):
            backoffice.login_link(self.system, "shop.dk", "test")
        (self.root / "var/www/shop.dk/_test").mkdir()
        (self.root / "var/www/shop.dk/_test/VNS.Harbor.dll").write_text("")
        self.assertEqual(backoffice.backoffice_user(self.system, "shop.dk", "test"), "editor@shop.dk")
        link = backoffice.login_link(self.system, "shop.dk", "test")
        self.assertTrue(link.startswith("http://test.shop.dk/umbraco/vns-harbor/login?token="))
        written = json.loads((self.root / "var/www/shop.dk/_test/vns-harbor.json").read_text())
        self.assertEqual(written["environment"], "test")

    def test_harbors_address_is_the_admin_site_here(self):
        (self.root / "etc/systemd/system/admin.example.test.service").write_text("[Service]\nWorkingDirectory=/var/www/admin.example.test/app\n")
        (self.root / "etc/apache2/sites-available/admin.example.test.conf").write_text(
            "<VirtualHost *:443>\n  ServerName admin.example.test\n  SSLEngine On\n</VirtualHost>\n")
        self.run_harbor("site", "connect", "shop.dk")
        data = json.loads((self.root / "var/www/shop.dk/_publish/vns-harbor.json").read_text())
        self.assertEqual(data["harbor"], "https://admin.example.test")

    def test_an_environment_on_another_server_is_connected_over_ssh(self):
        target = self.root / "var/www/shop.dk/scripts/targets/production"
        target.mkdir(parents=True)
        (target / "publish_prod.sh").write_text("PROD_IP='10.0.0.9'\nPROD_USER='deploy'\nPROD_SSH_PORT='22'\nPROD_FOLDER='shop.dk'\n"
                                                "PROD_BINDING='shop.dk'\nPROD_HTTPS=y\n")
        self.run_harbor("site", "backoffice-user", "shop.dk", "editor@shop.dk")
        self.system = RecordingSystem(root=self.root, answers={"ssh": ""})
        backoffice.connect(self.system, "shop.dk", "production", harbor_url="https://admin.example.test")
        sent = next(index for index, command in enumerate(self.system.commands) if "vns-harbor.json.new" in command)
        self.assertTrue(self.system.commands[sent].startswith("ssh -p 22"))
        self.assertIn("deploy@10.0.0.9 sudo -n sh -c", self.system.commands[sent])
        self.assertIn("chown root:www-data /var/www/shop.dk/vns-harbor.json.new", self.system.commands[sent])
        data = json.loads(self.system.inputs[sent])
        self.assertEqual((data["environment"], data["harbor"]), ("production", "https://admin.example.test"))
        self.assertNotIn(data["token"], " ".join(self.system.commands))
        # Not published with the package there: no link, the Backend button opens the login
        self.system = RecordingSystem(root=self.root, answers={"ssh": Result(1)})
        with self.assertRaises(Exception):
            backoffice.login_link(self.system, "shop.dk", "production")
        self.assertTrue(any("test -f /var/www/shop.dk/VNS.Harbor.dll" in command for command in self.system.commands))

    def test_the_user_can_be_taken_away(self):
        self.run_harbor("site", "backoffice-user", "shop.dk", "editor@shop.dk")
        self.run_harbor("site", "backoffice-user", "shop.dk")
        self.assertEqual(backoffice.backoffice_user(self.system, "shop.dk"), "")
        self.assertTrue(backoffice.uses_package(self.system, backoffice.site_named(self.system, "shop.dk")))

    def test_a_copy_without_its_project_has_the_package_by_its_dll(self):
        """An environment managed from another server has only its build here: the package is seen in it"""
        copy = self.root / "var/www/copy.dk"
        copy.mkdir(parents=True)
        site = backoffice.site_named(self.system, "copy.dk")
        self.assertFalse(backoffice.uses_package(self.system, site), "no project, no dll: no Backoffice login there")
        (copy / "VNS.Harbor.dll").write_text("")
        self.assertTrue(backoffice.uses_package(self.system, site))


    def importer(self, answers):
        """A fake site: each request answered from the list in turn, as (status, json) or an HTTPError code"""
        import io
        import urllib.error
        sent = []

        class Opener:
            def open(self, request, timeout):
                sent.append((request.get_method(), request.full_url, dict(request.header_items())))
                status, body = answers.pop(0)
                if status >= 400:
                    raise urllib.error.HTTPError(request.full_url, status, "", {}, io.BytesIO(json.dumps(body).encode()))
                response = mock.MagicMock(status=status)
                response.read.return_value = json.dumps(body).encode()
                response.__enter__.return_value = response
                return response
        return Opener(), sent

    def test_usync_imports_what_was_synced_while_the_site_runs(self):
        """After a settings sync the destination imported nothing unless it was restarted (aogtillon.dk, 1.0.92)"""
        job = "a" * 32
        opener, sent = self.importer([(202, {"id": job}), (200, {"state": "running"}),
                                      (200, {"state": "done", "changed": 12, "failed": 0, "seconds": 3.2})])
        self.assertTrue(backoffice.usync_import(self.system, "shop.dk", "main", label="Production", opener=opener, sleep=lambda s: None))
        method, url, headers = sent[0]
        self.assertEqual((method, url), ("POST", "https://shop.dk/umbraco/vns-harbor/import"))
        # A command signed with the site's login key, which a login link never is
        payload, signature = headers["X-harbor-command"].split(".")
        key = json.loads((self.root / "etc/harbor/secrets/sites/shop.dk/connection/main.json").read_text())["login_key"]
        self.assertEqual(decode(signature), hmac.new(key.encode(), payload.encode(), hashlib.sha256).digest())
        command = json.loads(decode(payload))
        self.assertEqual((command["action"], command["group"], command["environment"]), ("import", "Settings", "main"))
        self.assertNotIn("user", command)
        self.assertEqual(sent[2][1], f"https://shop.dk/umbraco/vns-harbor/import/{job}")
        self.assertIn("Production: uSync imported the settings: 12 items changed (3.2 s)", self.system.said)

    def test_what_uSync_could_not_import_is_told(self):
        opener, _ = self.importer([(202, {"id": "b" * 32}), (200, {"state": "done", "changed": 1, "failed": 1, "problems": ["Home: no such type"]})])
        self.assertFalse(backoffice.usync_import(self.system, "shop.dk", "main", opener=opener, sleep=lambda s: None))
        self.assertIn("main: Home: no such type", self.system.said)

    def test_an_import_an_older_package_skipped_is_told(self):
        """The package imported once, and answered 0 changed to every import after it until the site restarted"""
        for answer, told in (({"changed": 0}, True), ({"changed": 2}, False), ({"changed": 0, "processed": 75}, False)):
            opener, _ = self.importer([(202, {"id": "e" * 32}), (200, {"state": "done", **answer})])
            self.system = RecordingSystem(root=self.root)
            self.assertTrue(backoffice.usync_import(self.system, "shop.dk", "main", opener=opener))
            self.assertEqual(any("VNS.Harbor package is older" in line for line in self.system.said), told, answer)

    def test_what_was_changed_is_named_to_who_asked(self):
        done = (200, {"state": "done", "changed": 1, "processed": 9, "items": ["Shop (ContentType, Create)"]})
        for names in (True, False):
            opener, _ = self.importer([(202, {"id": "f" * 32}), done])
            self.system = RecordingSystem(root=self.root)
            backoffice.usync_import(self.system, "shop.dk", "main", opener=opener, names=names)
            self.assertEqual("main: changed Shop (ContentType, Create)" in self.system.said, names)

    def test_the_settings_are_imported_when_asked_for(self):
        """Harbor's AI made a document type's files and could only tell the user to import them, or restart the site"""
        settings = self.root / "var/www/shop.dk/_publish/appsettings.json"
        settings.write_text('{"uSync": {"Settings": {"ExportOnSave": "All"}}}')
        with mock.patch.object(backoffice, "usync_import", return_value=True) as asked:
            self.run_harbor("site", "import-settings", "shop.dk")
            self.assertEqual(asked.call_args[0][1:], ("shop.dk", "main", ("Settings",)))
            # What is saved in the backoffice is not in the files: an import could undo it
            asked.reset_mock()
            settings.write_text('{"uSync": {"Settings": {"ExportOnSave": "None"}}}')
            self.assertEqual(main(["site", "import-settings", "shop.dk"], self.system), 1)
            asked.assert_not_called()
            settings.write_text("{}")
            for answer in (None, False):
                asked.return_value = answer
                self.assertEqual(main(["site", "import-settings", "shop.dk"], self.system), 1)

    def test_content_is_exported_and_imported_by_the_package(self):
        with mock.patch.object(backoffice, "usync_import", return_value=True) as asked:
            for action in ("export", "import"):
                self.run_harbor("site", "content", action, "shop.dk")
                self.assertEqual((asked.call_args[0][1:], asked.call_args[1]["action"]), (("shop.dk", "main", ("Content",)), action + "-content"))
            for answer in (None, False):
                asked.return_value = answer
                self.assertEqual(main(["site", "content", "import", "shop.dk"], self.system), 1)
        # Where the files are is said: the folder the package writes to
        self.assertIn(f'Folder = "{backoffice.CONTENT_FOLDER}"', (ROOT / "nuget/UsyncContent.cs").read_text())
        opener, sent = self.importer([(202, {"id": "a" * 32}), (200, {"state": "done", "processed": 7, "seconds": 0.4})])
        self.system = RecordingSystem(root=self.root)
        self.assertTrue(backoffice.usync_import(self.system, "shop.dk", "main", ("Content",), opener=opener, action="export-content"))
        self.assertEqual(json.loads(decode(sent[0][2]["X-harbor-command"].split(".")[0]))["action"], "export-content")
        self.assertTrue(any("7 files" in line and line.endswith("/" + backoffice.CONTENT_FOLDER) for line in self.system.said), self.system.said)
        # A package from before it refuses the command
        opener, _ = self.importer([(401, {})])
        self.assertIsNone(backoffice.usync_import(self.system, "shop.dk", "main", ("Content",), opener=opener, action="import-content"))
        self.assertTrue(any("package is older and cannot do this" in line for line in self.system.said))

    def test_a_publish_says_nothing_of_usync_where_it_is_not_installed(self):
        """A site with a uSync folder left behind but no uSync warned twice on each publish that uSync could not import"""
        site = self.root / "var/www/shop.dk"
        (site / "uSync/v17").mkdir(parents=True)
        with mock.patch.object(backoffice, "usync_import", return_value=None) as asked:
            backoffice.import_after_publish(self.system, "shop.dk")
            asked.assert_not_called()
            self.assertEqual(self.system.said, [])
            # With uSync in its project: imported (and told where it could not be)
            (site / "Shop.csproj").write_text(PROJECT.replace("</ItemGroup>", '<PackageReference Include="uSync" Version="17.0.0" /></ItemGroup>'))
            backoffice.import_after_publish(self.system, "shop.dk")
            asked.assert_called_once()

    def test_an_older_package_or_none_uSync_leaves_it_as_before(self):
        opener, _ = self.importer([(404, {})])
        self.assertIsNone(backoffice.usync_import(self.system, "shop.dk", "main", opener=opener))
        opener, _ = self.importer([(409, {"error": "uSync is not installed on this site"})])
        self.assertIsNone(backoffice.usync_import(self.system, "shop.dk", "main", opener=opener))
        self.assertTrue(any("uSync is not installed" in line for line in self.system.said))
        # Content after settings, for data
        opener, sent = self.importer([(202, {"id": "c" * 32}), (200, {"state": "done"}), (202, {"id": "d" * 32}), (200, {"state": "done"})])
        self.assertTrue(backoffice.usync_import(self.system, "shop.dk", "main", ("Settings", "Content"), opener=opener))
        groups = [json.loads(decode(headers["X-harbor-command"].split(".")[0]))["group"] for method, url, headers in sent if method == "POST"]
        self.assertEqual(groups, ["Settings", "Content"])


class AdminScriptTests(unittest.TestCase):
    def test_the_admin_script_is_valid(self):
        node = subprocess.run(["which", "node"], capture_output=True, text=True).stdout.strip()
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run([node, "--check", str(ROOT / "admin/static/app.js")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
