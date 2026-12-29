"""harbor site setup against setup_site.sh (frozen in tests/legacy): the same files and the same programs run"""
import tempfile
import unittest

from tests.harness import APACHE, Server, as_migrated, harbor_commands
from tests.test_core_bindings import NEEDS_BASH_4
from harbor.cli import main
from harbor.core.system import Result
from harbor.sites.setup import folder_kind

PROJECT = '<Project Sdk="Microsoft.NET.Sdk.Web">\n  <PropertyGroup>\n    <TargetFramework>net10.0</TargetFramework>\n  </PropertyGroup>\n</Project>\n'


def html(server):
    (server.root / "var/www/blog.dk").mkdir()
    (server.root / "var/www/blog.dk/index.html").write_text("<h1>Blog</h1>")


def project(server, built=True, umbraco=False):
    site = server.root / "var/www/shop.dk"
    site.mkdir()
    (site / "Shop.csproj").write_text(PROJECT.replace("</Project>", '  <ItemGroup><PackageReference Include="Umbraco.Cms" Version="17.0.0" /></ItemGroup>\n</Project>') if umbraco else PROJECT)
    if built:
        (site / "_publish").mkdir()
        (site / "_publish/Shop.dll").write_bytes(b"\x00")


def build(server):
    site = server.root / "var/www/app.dk"
    site.mkdir()
    (site / "App.dll").write_bytes(b"\x00")
    (site / "App.runtimeconfig.json").write_text("{}")
    (site / "App.deps.json").write_text('{"libraries": {"Umbraco.Cms/17.0.0": {}}}')


@NEEDS_BASH_4
class SetupSiteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.old = Server(folder.name, "old")
        self.new = Server(folder.name, "new")

    def compare(self, make, *args):
        for server in (self.old, self.new):
            make(server)
        result = self.old.run_legacy("setup_site.sh", *args)
        # Set up from the command, it is waited for until it answers, and its whole folder is www-data's: Harbor's own,
        # which the script did not
        system = self.new.system(answers={"curl": "200"})
        code = main(["site", "setup", *args], system)
        self.assertEqual(code, result.returncode, (result.stdout, result.stderr, system.said))
        self.assertEqual(*as_migrated(self, self.new.files(), self.old.files()))
        checks = ("systemctl is-active --quiet", "curl -s -o /dev/null", "chown www-data /var/www", "env SITE=")
        self.assertEqual([line for line in harbor_commands(system) if not line.startswith(checks)], self.old.commands())
        return result, system

    def test_static_files(self):
        for certificate in ("n", "y"):
            with self.subTest(certificate=certificate):
                self.setUp()
                result, system = self.compare(html, "blog.dk", "blog.dk", certificate)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_project_with_a_build_and_without(self):
        for built in (True, False):
            for umbraco in (False, True):
                with self.subTest(built=built, umbraco=umbraco):
                    self.setUp()
                    result, system = self.compare(lambda server: project(server, built, umbraco), "shop.dk", "shop.dk", "n", "Test")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(any("dotnet publish" in line for line in system.commands), not built)

    def test_a_build_with_https(self):
        result, system = self.compare(build, "app.dk", "app.dk", "y")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_answering_any_name(self):
        result, system = self.compare(html, "blog.dk", "*", "n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.new.root / "etc/apache2/sites-enabled/00-vns-default.conf").is_symlink())

    def test_what_cannot_be_set_up(self):
        def with_service(server):
            project(server)
            (server.root / "etc/systemd/system/shop.dk.service").write_text("[Service]\n")
        result, system = self.compare(with_service, "shop.dk", "shop.dk", "n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(system.said[-1], result.stderr.strip().splitlines()[-1])


APP = "from flask import Flask\napp = Flask(__name__)\n"
MAC = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X"


class CopiedInTests(unittest.TestCase):
    """A folder copied into /var/www as it was somewhere else, set up by Harbor"""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.server = Server(folder.name, "new")

    def site(self, name, files):
        root = self.server.root / "var/www" / name
        root.mkdir()
        for path, content in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(content if isinstance(content, bytes) else content.encode())
        return root

    def setup_site(self, *args, **answers):
        system = self.server.system(answers={"curl": "200", **answers})
        return main(["site", "setup", *args], system), system

    def config(self, name):
        return self.server.root / f"etc/apache2/sites-available/{name}.conf"

    def test_a_python_app_with_its_harbor_json_and_a_venv_from_elsewhere(self):
        root = self.site("files.example.com", {
            "app/app.py": APP, "app/requirements.txt": "flask\n", "data/files.sqlite3": "data", "wwwroot/robots.txt": "", "venv/bin/pip": "#!/elsewhere",
            "wwwroot/._robots.txt": MAC, "harbor.json": '{"kind": "python", "app": "app/app.py:app", "requirements": "app/requirements.txt", "wwwroot": "wwwroot"}'})
        code, system = self.setup_site("files.example.com", "files.example.com", "y")
        self.assertEqual(code, 0, system.said)
        self.assertEqual(system.pending, [], "every step planned was taken")
        self.assertIn("sudo -u www-data -H -- python3 -m venv --clear /var/www/files.example.com/venv", system.commands)
        self.assertTrue(any(line.endswith("-r /var/www/files.example.com/app/requirements.txt") for line in system.commands))
        service = next((self.server.root / "etc/systemd/system").glob("*.service")).read_text()
        self.assertIn("WorkingDirectory=/var/www/files.example.com/app\n", service)
        config = self.config("files.example.com").read_text()
        # Never the site's folder, with its data: wwwroot alone
        self.assertEqual({line.split()[1] for line in config.splitlines() if "DocumentRoot " in line}, {"/var/www/files.example.com/wwwroot"})
        self.assertIn("SSLEngine On", config)
        self.assertIn("a2ensite files.example.com.conf", system.commands)
        self.assertEqual((root / "data/files.sqlite3").read_text(), "data")
        self.assertFalse((root / "wwwroot/._robots.txt").exists())

    def test_a_venv_without_requirements_is_kept_beside(self):
        root = self.site("app.dk", {"main.py": APP, "venv/bin/pip": "old"})
        code, system = self.setup_site("app.dk", "app.dk", "n")
        self.assertEqual(code, 0, system.said)
        self.assertEqual((root / "venv.before/bin/pip").read_text(), "old")

    def test_a_project_copied_from_a_mac(self):
        root = self.site("shop.dk", {"Shop.csproj": PROJECT, "._Shop.csproj": MAC, "Program.cs": "", "._Program.cs": MAC, "._mine": "not macOS's"})
        code, system = self.setup_site("shop.dk", "shop.dk", "n")
        self.assertEqual(code, 0, system.said)
        self.assertEqual(sorted(path.name for path in root.glob("._*")), ["._mine"])
        # A folder closed to others when it was copied: the site can enter it before its service starts
        self.assertLess(system.commands.index("chown www-data /var/www/shop.dk"),
                        next(index for index, line in enumerate(system.commands) if line.startswith("systemctl restart")))

    def test_a_projects_sqlite_database_is_brought_to_where_it_runs(self):
        settings = '{"ConnectionStrings": {"umbracoDbDSN": "Data Source=|DataDirectory|/Umbraco.sqlite.db;Cache=Shared", "umbracoDbDSN_ProviderName": "Microsoft.Data.Sqlite"}}'
        umbraco = PROJECT.replace("</Project>", '<ItemGroup><PackageReference Include="Umbraco.Cms" /></ItemGroup></Project>')
        files = {"Site.csproj": umbraco, "appsettings.json": settings, "umbraco/Data/Umbraco.sqlite.db": "content", "umbraco/Data/Umbraco.sqlite.db-wal": "newest",
                 "wwwroot/media/1/logo.svg": "logo"}
        root = self.site("new.dk", files)
        self.assertEqual(self.setup_site("new.dk", "new.dk", "n")[0], 0)
        self.assertEqual((root / "_publish/umbraco/Data/Umbraco.sqlite.db").read_text(), "content")
        self.assertEqual((root / "_publish/umbraco/Data/Umbraco.sqlite.db-wal").read_text(), "newest")
        self.assertEqual((root / "_publish/wwwroot/media/1/logo.svg").read_text(), "logo")
        # The one the site ran on already is kept, without the project's -wal beside it
        root = self.site("ran.dk", {**files, "_publish/Site.dll": "", "_publish/umbraco/Data/Umbraco.sqlite.db": "live"})
        self.assertEqual(self.setup_site("ran.dk", "ran.dk", "n")[0], 0)
        self.assertEqual((root / "_publish/umbraco/Data/Umbraco.sqlite.db").read_text(), "live")
        self.assertFalse((root / "_publish/umbraco/Data/Umbraco.sqlite.db-wal").exists())
        # Never a file from elsewhere on the server
        root = self.site("link.dk", {name: text for name, text in files.items() if "sqlite" not in name})
        (root / "umbraco/Data").mkdir(parents=True)
        (self.server.root / "secret").write_text("root's")
        (root / "umbraco/Data/Umbraco.sqlite.db").symlink_to(self.server.root / "secret")
        self.assertEqual(self.setup_site("link.dk", "link.dk", "n")[0], 0)
        self.assertFalse((root / "_publish/umbraco/Data/Umbraco.sqlite.db").exists())

    def test_a_setup_that_failed_can_be_tried_again(self):
        self.site("app.dk", {"app.py": APP, "requirements.txt": "nothing-of-that-name\n"})
        failing = {"sudo -u www-data -H -- /var/www/app.dk/venv/bin/pip": Result(1, "", "no such package")}
        code, system = self.setup_site("app.dk", "app.dk", "y", **failing)
        self.assertEqual(code, 1)
        self.assertFalse(self.config("app.dk").exists(), "the config for its certificate is gone: it is not set up")
        self.assertEqual(self.setup_site("app.dk", "app.dk", "y")[0], 0)

    def test_one_that_does_not_answer_is_said(self):
        self.site("app.dk", {"app.py": APP})
        code, system = self.setup_site("app.dk", "app.dk", "n", curl="500")
        self.assertEqual(code, 1)
        self.assertIn("after it was set up", system.said[-1])

    def test_source_code_is_never_set_up_as_static_files(self):
        for name, files, said in (
                ("one.dk", {"Shop.sln": "", "src/Shop/Shop.csproj": PROJECT, "src/Shop/appsettings.json": "{}"}, "src/Shop/Shop.csproj"),
                ("two.dk", {"app/app.py": "from shop import app\n"}, "harbor.json"),
                ("three.dk", {"server.py": "print()\n"}, "harbor.json"),
                ("four.dk", {"harbor.json": '{"kind": "csharp"}', "index.html": ""}, "holds none")):
            with self.subTest(name):
                root = self.site(name, files)
                kind, problem = folder_kind(root)
                self.assertEqual(kind, "")
                self.assertIn(said, problem)
                self.assertEqual(self.setup_site(name, name, "n")[0], 1)
                self.assertFalse(self.config(name).exists())
        # A page of its own, with a project to download: static files
        self.assertEqual(folder_kind(self.site("five.dk", {"index.html": "", "samples/A/A.csproj": PROJECT})), ("html", ""))


if __name__ == "__main__":
    unittest.main()
