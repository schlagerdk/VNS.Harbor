"""An HTML site whose folder now holds a Python app or a C# project or build, made a site of that kind with its bindings,
aliases and certificate kept (harbor/sites/convert_kind.py)"""
from pathlib import Path
import tempfile
import unittest

from tests.harness import Server
from harbor.sites import convert_kind

CONFIG = """<VirtualHost *:80>
  ServerName shop.example.com
  ServerAlias www.shop.example.com
  DocumentRoot /var/www/shop.example.com
</VirtualHost>

<VirtualHost *:443>
  ServerName shop.example.com
  ServerAlias www.shop.example.com
  DocumentRoot /var/www/shop.example.com
  SSLEngine On
  SSLCertificateFile /etc/ssl/certs/shop.example.com_ecc/fullchain.cer
</VirtualHost>
"""


class DetectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_flask_in_the_folder(self):
        self.write("app.py", "from flask import Flask\napp = Flask(__name__)\n")
        self.write("requirements.txt", "flask\n")
        self.assertEqual(convert_kind.python_app(self.root), {"folder": str(self.root), "module": "app", "object": "app", "asgi": False,
                                                              "requirements": str(self.root / "requirements.txt")})

    def test_fastapi_in_app_is_asgi(self):
        self.write("app/main.py", "from fastapi import FastAPI\napi: FastAPI = FastAPI()\n")
        found = convert_kind.python_app(self.root)
        self.assertEqual((found["folder"], found["module"], found["object"], found["asgi"], found["requirements"]), (str(self.root / "app"), "main", "api", True, ""))

    def test_django(self):
        self.write("manage.py", "import django\n")
        self.write("shop/wsgi.py", "from django.core.wsgi import get_wsgi_application\napplication = get_wsgi_application()\n")
        found = convert_kind.python_app(self.root)
        self.assertEqual((found["folder"], found["module"], found["object"], found["asgi"]), (str(self.root), "shop.wsgi", "application", False))

    def test_static_files_and_python_without_an_app_are_not_an_app(self):
        self.write("index.html", "<h1>Hi</h1>")
        self.write("app.py", "print('a script, not an app')\n")
        self.assertIsNone(convert_kind.python_app(self.root))

    def test_only_an_html_site_is_convertible(self):
        config, service = self.root / "site.conf", self.root / "site.service"
        site = self.root / "site"
        site.mkdir()
        (site / "Shop.csproj").write_text("<Project />")
        self.assertEqual(convert_kind.convertible(site, config, service), "", "no Apache config: Set up site, not this")
        config.write_text(CONFIG)
        self.assertEqual(convert_kind.convertible(site, config, service), "csharp")
        service.write_text("[Service]")
        self.assertEqual(convert_kind.convertible(site, config, service), "", "a service already: not an HTML site")


class SettingsTests(unittest.TestCase):
    """harbor.json in the site's folder: what Harbor would guess, said, each key optional"""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_what_it_says_goes_before_what_is_guessed(self):
        self.write("app.py", "from flask import Flask\napp = Flask(__name__)\n")
        self.write("src/server.py", "import os\nsite = build()\n")
        self.write("src/packages.txt", "flask\n")
        self.write("harbor.json", '{"kind": "python", "app": "src/server.py:site", "asgi": true, "requirements": "src/packages.txt", "wwwroot": "public"}')
        self.assertEqual(convert_kind.python_app(self.root), {"folder": str(self.root / "src"), "module": "server", "object": "site", "asgi": True,
                                                              "requirements": str(self.root / "src/packages.txt")})
        self.assertEqual(convert_kind.static_folder(self.root, "python"), self.root / "public")

    def test_kind_decides_what_it_is_made(self):
        config, service = self.root / "site.conf", self.root / "site.service"
        config.write_text("ServerName x")
        site = self.root / "site"
        (site / "_publish").mkdir(parents=True)
        (site / "_publish/Shop.dll").write_text("")
        (site / "_publish/Shop.runtimeconfig.json").write_text("{}")
        (site / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
        self.assertEqual(convert_kind.convertible(site, config, service), "python", "guessed: a Python app first")
        (site / "harbor.json").write_text('{"kind": "csharp"}')
        self.assertEqual(convert_kind.convertible(site, config, service), "csharp")

    def test_a_wrong_one_is_said(self):
        for text, said in (("{nope", "not JSON"), ('{"port": 80}', "port is not one of"), ('{"asgi": "yes"}', "asgi is true or false"),
                           ('{"kind": "php"}', "kind is python or csharp"), ('{"wwwroot": "../etc"}', "not a path in the site's folder"),
                           ('{"app": "app/app.py:no-name"}', "app is the app's file")):
            with self.subTest(text=text):
                self.write("harbor.json", text)
                with self.assertRaisesRegex(ValueError, said):
                    convert_kind.settings(self.root)


class RootFilesTests(unittest.TestCase):
    """The index.html an HTML site served from its folder's root: moved to wwwroot, deleted or kept, as chosen"""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("index.html", "robots.txt", "requirements.txt", ".htaccess", "app.py"):
            (self.root / name).write_text(name)
        self.said = []
        self.system = type("S", (), {"say": lambda _, text: self.said.append(text), "warn": lambda _, text: self.said.append("! " + text)})()

    def test_only_the_static_files_are_asked_about(self):
        self.assertEqual(convert_kind.root_files(self.root), ["index.html", "robots.txt"])

    def test_moved_deleted_or_kept(self):
        (self.root / "wwwroot").mkdir()
        (self.root / "wwwroot/robots.txt").write_text("the app's own")
        convert_kind.handle_root_files(self.system, self.root, "python", "move")
        self.assertEqual((self.root / "wwwroot/index.html").read_text(), "index.html")
        self.assertEqual((self.root / "wwwroot/robots.txt").read_text(), "the app's own", "wwwroot's own is not overwritten")
        self.assertTrue((self.root / "robots.txt").is_file())
        self.assertIn("! Left in the folder's root, as wwwroot has its own: robots.txt", self.said)
        convert_kind.handle_root_files(self.system, self.root, "python", "keep")
        self.assertTrue((self.root / "robots.txt").is_file())
        convert_kind.handle_root_files(self.system, self.root, "python", "delete")
        self.assertEqual(convert_kind.root_files(self.root), [])
        self.assertTrue((self.root / "requirements.txt").is_file())


class ConvertPythonTests(unittest.TestCase):
    def test_a_python_site_with_its_bindings_and_certificate_kept(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = Server(folder.name, "new")
        site = server.root / "var/www/shop.example.com"
        site.mkdir(parents=True)
        (site / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
        (site / "requirements.txt").write_text("fastapi\n")
        (site / "index.html").write_text("<h1>the static page</h1>")
        config = server.root / "etc/apache2/sites-available/shop.example.com.conf"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(CONFIG)
        system = server.system()
        convert_kind.convert(system, "shop.example.com", "move")
        self.assertTrue((site / "wwwroot/index.html").is_file(), "moved to wwwroot, as chosen")
        commands = system.commands
        self.assertIn("sudo -u www-data -H -- python3 -m venv /var/www/shop.example.com/venv", commands)
        self.assertIn("sudo -u www-data -H -- /var/www/shop.example.com/venv/bin/pip install --no-cache-dir --disable-pip-version-check -r /var/www/shop.example.com/requirements.txt", commands)
        self.assertIn("sudo -u www-data -H -- /var/www/shop.example.com/venv/bin/pip install --no-cache-dir --disable-pip-version-check gunicorn uvicorn", commands)
        service = (server.root / "etc/systemd/system").glob("*.service")
        text = next(service).read_text()
        self.assertIn("WorkingDirectory=/var/www/shop.example.com\n", text)
        self.assertRegex(text, r"ExecStart=/var/www/shop.example.com/venv/bin/gunicorn --bind 127.0.0.1:\d+ -k uvicorn.workers.UvicornWorker main:app\n")
        conf = config.read_text()
        # Its binding, aliases and certificate as they were; its visits sent to the app
        self.assertIn("ServerName shop.example.com\n  ServerAlias www.shop.example.com", conf)
        self.assertIn("SSLEngine On", conf)
        self.assertRegex(conf, r"RewriteRule \^/\?\(\.\*\)\$ http://127.0.0.1:\d+/\$1 \[P,NE,L\]")
        # Its front page always the app's, also with an index.html moved to wwwroot
        self.assertRegex(conf, r"RewriteRule \^/\$ http://127.0.0.1:\d+/ \[P,NE,L\]")
        # What is in wwwroot is Apache's own: the rest goes to the app
        self.assertIn("RewriteCond %{DOCUMENT_ROOT}%{REQUEST_URI} !-f", conf)
        self.assertNotIn("--issue", " ".join(commands), "no new certificate")
        self.assertIn("is a Python site now: https://shop.example.com/ (aliases: www.shop.example.com)", system.said[-1])


class ConvertCsharpTests(unittest.TestCase):
    def test_a_csharp_build_set_up_as_set_up_site_does_without_a_new_certificate(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = Server(folder.name, "new")
        site = server.root / "var/www/shop.example.com"
        (site / "_publish").mkdir(parents=True)
        (site / "_publish/Shop.dll").write_text("")
        (site / "_publish/Shop.runtimeconfig.json").write_text("{}")
        config = server.root / "etc/apache2/sites-available/shop.example.com.conf"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(CONFIG)
        enabled = server.root / "etc/apache2/sites-enabled/shop.example.com.conf"
        enabled.parent.mkdir(parents=True, exist_ok=True)
        enabled.symlink_to("../sites-available/shop.example.com.conf")
        system = server.system()
        convert_kind.convert(system, "shop.example.com")
        self.assertNotIn("--issue", " ".join(system.commands), "the certificate it has is used")
        self.assertTrue(any(path.name.endswith(".service") for path in (server.root / "etc/systemd/system").iterdir()))
        conf = config.read_text()
        self.assertIn("ServerName shop.example.com\n  ServerAlias www.shop.example.com", conf)
        self.assertIn("SSLEngine On", conf)
        self.assertIn("is a C# site now: https://shop.example.com/ (aliases: www.shop.example.com)", system.said[-1])


class ConvertToHtmlTests(unittest.TestCase):
    """A Python site whose folder's root holds HTML pages again, made an HTML site (dl.502.dk, its app moved elsewhere)"""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = Server(folder.name, "new")
        self.site = self.server.root / "var/www/shop.example.com"
        for name, text in (("index.html", "<h1>morse</h1>"), ("css/site.css", "h1{}"), ("app/settings.yml", "the app's settings"),
                           ("venv/bin/python3", ""), ("data/links.json", "{}"), ("upload/a.png", ""), ("harbor.json", "{}"), ("wwwroot/robots.txt", "")):
            path = self.site / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.config = self.server.root / "etc/apache2/sites-available/shop.example.com.conf"
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_text(CONFIG.replace("DocumentRoot /var/www/shop.example.com\n  SSLEngine", "DocumentRoot /var/www/shop.example.com/wwwroot\n  SSLEngine"))
        self.service = self.server.root / "etc/systemd/system/shop.example.com.service"
        self.service.parent.mkdir(parents=True, exist_ok=True)
        self.service.write_text("[Service]\nExecStart=/var/www/shop.example.com/venv/bin/gunicorn --bind 127.0.0.1:4003 app:app\n")
        (self.server.root / "var/lib/vns-roots/shop.example.com").mkdir(parents=True)

    def test_offered_with_html_pages_and_what_the_app_left_listed(self):
        self.assertTrue(convert_kind.html_convertible(self.site, self.config, self.service))
        # A folder of static files alone stays (css/, upload/ of an image, wwwroot/); one with any other file is the app's (data/)
        self.assertEqual(convert_kind.leftovers(self.site), ["app", "data", "harbor.json", "venv"])
        self.assertFalse(convert_kind.html_convertible(self.site, self.config, self.service, ["prod"]), "not with environments")
        # Its app still there: it is still a Python site, whatever pages lie beside it
        (self.site / "app/app.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
        self.assertFalse(convert_kind.html_convertible(self.site, self.config, self.service))
        (self.site / "app/app.py").unlink()
        (self.site / "index.html").unlink()
        self.assertFalse(convert_kind.html_convertible(self.site, self.config, self.service), "not without a page")

    def test_made_an_html_site_its_app_moved_out_and_its_certificate_kept(self):
        system = self.server.system()
        convert_kind.convert_to_html(system, "shop.example.com", "move")
        self.assertFalse(self.service.exists())
        self.assertFalse((self.server.root / "var/lib/vns-roots/shop.example.com").exists(), "the root its service ran in")
        self.assertIn("systemctl disable --now shop.example.com", system.commands)
        conf = self.config.read_text()
        self.assertIn("DocumentRoot /var/www/shop.example.com\n", conf)
        self.assertIn("ServerName shop.example.com\n  ServerAlias www.shop.example.com", conf)
        self.assertIn("SSLEngine On", conf)
        self.assertNotIn("127.0.0.1:4003", conf)
        self.assertNotIn("--issue", " ".join(system.commands), "no new certificate")
        self.assertEqual(sorted(path.name for path in self.site.iterdir()), ["css", "index.html", "upload", "wwwroot"])
        moved = next((self.server.root / "var/lib/harbor/converted/shop.example.com").iterdir())
        self.assertEqual(sorted(path.name for path in moved.iterdir()), ["app", "data", "harbor.json", "venv"])
        self.assertEqual(moved.stat().st_mode & 0o777, 0o700)
        self.assertIn("is an HTML site now: https://shop.example.com/ (aliases: www.shop.example.com)", system.said[-1])

    def test_deleted_when_chosen(self):
        convert_kind.convert_to_html(self.server.system(), "shop.example.com", "delete")
        self.assertFalse((self.site / "app").exists())
        self.assertFalse((self.server.root / "var/lib/harbor/converted").exists())

    def test_a_config_apache_refuses_is_put_back_as_it_was(self):
        from harbor.core.system import Result
        before = self.config.read_text()
        system = self.server.system(answers={"apache2ctl configtest": Result(1, "", "Syntax error")})
        with self.assertRaises(convert_kind.Stop):
            convert_kind.convert_to_html(system, "shop.example.com", "move")
        self.assertEqual(self.config.read_text(), before)
        self.assertNotIn("systemctl reload apache2", system.commands)

    def test_not_an_html_site_already_nor_one_without_pages(self):
        self.service.unlink()
        with self.assertRaises(convert_kind.Stop):
            convert_kind.convert_to_html(self.server.system(), "shop.example.com")


if __name__ == "__main__":
    unittest.main()
