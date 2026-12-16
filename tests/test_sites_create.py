"""harbor site create against create_site.sh (frozen in tests/legacy): the same files and the same programs run"""
import json
import re
import tempfile
import unittest
from unittest import mock

from tests.harness import Server, as_migrated, harbor_commands, without_temporary
from tests.test_core_bindings import NEEDS_BASH_4
from harbor.cli import main

PROJECT = '<Project Sdk="Microsoft.NET.Sdk.Web">\n  <PropertyGroup>\n    <TargetFramework>{framework}</TargetFramework>\n  </PropertyGroup>\n</Project>\n'
UUID = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
STAMP = re.compile(rb'(var cacheDate = ")[0-9]{12}(")')


DOTNET_10 = {"/usr/lib/dotnet/dotnet --list-sdks": "10.0.100 [/usr/lib/dotnet/sdk]",
             "/usr/lib/dotnet/dotnet --list-runtimes": "Microsoft.AspNetCore.App 10.0.1 [/usr/lib/dotnet/shared/Microsoft.AspNetCore.App]"}


def comparable(files):
    """The files without what differs each time: a new UUID, the minute the site was made, and the virtual environment.
    Nor .NET in /usr/lib/dotnet and its link: harbor has .NET 10 there (DOTNET_10), which the script never looked for."""
    found = {}
    for name, content in files.items():
        if "/venv/" in f"/{name}/" or name.startswith(("usr/lib/dotnet", "usr/bin/dotnet")):
            continue
        if isinstance(content, bytes):
            content = STAMP.sub(rb"\1STAMP\2", UUID.sub(b"UUID", content))
        found[name] = content
    return found


SEARCH = "dotnet package search VNS.Harbor --exact-match --format json"
VNS_HARBOR_VERSIONS = json.dumps({"version": 2, "problems": [], "searchResult": [{"sourceName": "nuget.org", "packages": [
    {"id": "VNS.Harbor", "version": version} for version in ("18.3.1.7", "18.3.2", "18.3.3.1", "17.9.9")]}]})


@NEEDS_BASH_4
def setUpModule():
    """nuget.org is never asked: the packages' versions are then dotnet package search's, answered here"""
    away = mock.patch("urllib.request.urlopen", side_effect=OSError("not asked in a test"))
    away.start()
    unittest.addModuleCleanup(away.stop)


class CreateSiteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.old = Server(folder.name, "old")
        self.new = Server(folder.name, "new")

    def compare(self, *args, stdin="", replies=None, make=None):
        if make:
            for server in (self.old, self.new):
                make(server)
        # .NET 10 is here on both, as on a server: harbor checks for it before making a C# site (the script did not)
        for server in (self.old, self.new):
            program = server.root / "usr/lib/dotnet/dotnet"
            program.parent.mkdir(parents=True, exist_ok=True)
            program.write_text("#!/bin/bash\n" + "".join(f'[[ "$*" == "{command.split(" ", 1)[1]}" ]] && echo "{answer}"\n' for command, answer in DOTNET_10.items()) + "exit 0\n")
            program.chmod(0o755)
            # And set up for the sites (harbor.core.dotnet.setup), as a server with .NET is
            link = server.root / "usr/bin/dotnet"
            link.parent.mkdir(parents=True, exist_ok=True)
            if not link.is_symlink():
                link.symlink_to("/usr/lib/dotnet/dotnet")
        self.old.log.write_text("")
        result = self.old.run_legacy("create_site.sh", *args, stdin=stdin)
        system = self.new.system(replies=replies or [], answers=DOTNET_10)
        code = main(["site", "create", *args], system)
        self.assertEqual(code, result.returncode, (result.stdout[-2000:], result.stderr, system.said))
        self.assertEqual(*as_migrated(self, comparable(self.new.files()), comparable(self.old.files())))
        self.maxDiff = None
        # The script ran the .NET installer with bash, which the fake server does not record
        # VNS.Harbor is added to an Umbraco 17+ site by harbor, which the script did not (test_umbraco_gets_vns_harbor)
        commands = [line for line in without_temporary(harbor_commands(system))
                    if not line.startswith("bash TEMP ") and not line.startswith(("dotnet add package VNS.Harbor", "dotnet package search "))
                    and not line.startswith("/usr/lib/dotnet/dotnet --list-")
                    # harbor sets up the service's security settings (lib/harden_service.py), which the script did not
                    and "harden_service.py" not in line
                    # harbor gives an HTML site's folder to www-data, which the script left root's (test_html)
                    and not re.fullmatch(r"chown -R www-data:www-data /var/www/[^/ ]+", line)
                    # and a C# site's project to www-data, as Fix permissions does (test_umbraco)
                    and not line.startswith("env SITE=")]
        # harbor gives a Python site's wwwroot to www-data too, which the script left root's (test_python)
        commands = [line.replace(" /var/www/app.dk/wwwroot", "") if line.startswith("chown -R www-data:www-data /var/www/app.dk/app ") else line for line in commands]
        self.assertEqual(commands, without_temporary(self.old.commands()))
        if code == 0:
            self.assertPlanned(system)
        return result, system

    def assertPlanned(self, system):
        """The admin's window shows every step from the start: the plan is the steps the creation took"""
        plans = [steps for kind, steps in system.events if kind == "plan"]
        self.assertEqual(len(plans), 1, system.events)
        self.assertEqual(plans[0], [text for kind, text in system.events if kind == "step"])

    def test_html(self):
        for certificate in ("n", "y"):
            with self.subTest(certificate=certificate):
                self.setUp()
                result, system = self.compare("blog.dk", "html", "", "", "", "blog.dk", "", "", certificate)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(system.said[-1], f"Site created: {'https' if certificate == 'y' else 'http'}://blog.dk/ (folder: blog.dk)")
                # Its folder is www-data's, as Fix permissions leaves it: not root's alone
                self.assertIn("chown -R www-data:www-data /var/www/blog.dk", system.commands)

    def test_python(self):
        result, system = self.compare("app.dk", "python", "", "", "", "app.dk", "", "", "y")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("/var/www/app.dk/venv/bin/pip install -r /var/www/app.dk/app/requirements.txt", system.commands)
        # Its wwwroot www-data's, as Fix permissions leaves it: Fix permissions showed on a new Python site (mintest)
        self.assertIn("chown -R www-data:www-data /var/www/app.dk/app /var/www/app.dk/venv /var/www/app.dk/wwwroot", system.commands)

    def test_umbraco(self):
        for version, certificate, publish in (("18.3.1", "n", "_publish"), ("18.3.1", "y", ""), ("17.2.0", "y", "_publish")):
            with self.subTest(version=version, certificate=certificate, publish=publish):
                self.setUp()
                result, system = self.compare("shop.dk", "csharp", "umbraco", version, "Shop", "shop.dk", publish, "Release", certificate)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(any("dotnet publish" in line for line in system.commands))
                # Its project www-data's, as Fix permissions leaves it, not root's alone
                self.assertTrue(any(line.startswith("env SITE=shop.dk ROOT=/var/www/shop.dk python3 ") and line.endswith("lib/site_permissions.py")
                                    for line in system.commands), system.commands)

    def test_umbraco_gets_vns_harbor(self):
        # Umbraco 18 and newer: the package's versions follow Umbraco's, and a site gets the newest for its own
        for version, expected in (("18.3.1", True), ("17.2.0", False)):
            with self.subTest(version=version):
                self.setUp()
                result, system = self.compare("shop.dk", "csharp", "umbraco", version, "Shop", "shop.dk", "_publish", "Release", "y")
                self.assertEqual("dotnet package search VNS.Harbor --exact-match --format json" in system.commands, expected)
        for version, added in (("18.3.1", "18.3.3.1"), ("19.0.0", None)):
            with self.subTest(version=version):
                system = Server(tempfile.mkdtemp(), "x").system(answers={SEARCH: VNS_HARBOR_VERSIONS})
                self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", version, "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
                adds = [line for line in system.commands if line.startswith("dotnet add package VNS.Harbor")]
                if added:
                    self.assertEqual(adds, ["dotnet add package VNS.Harbor -v " + added])
                else:
                    # Umbraco 19 before VNS.Harbor has a version for it: the 18 one made its restore fail, and the site was not made
                    self.assertEqual(adds, [])
                    self.assertIn("VNS.Harbor has no version for Umbraco 19 yet. Add it to the project later: dotnet add package VNS.Harbor", system.said)
        # Not found on the package source: the site is made all the same, and it says so
        system = Server(tempfile.mkdtemp(), "x").system(answers={SEARCH: VNS_HARBOR_VERSIONS, "dotnet add package VNS.Harbor": __import__("harbor.core.system", fromlist=["Result"]).Result(1)})
        self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", "18.3.1", "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
        self.assertIn("VNS.Harbor could not be added. Add it to the project later: dotnet add package VNS.Harbor", system.said)

    def test_umbraco_gets_the_packages_of_its_own_major_version(self):
        # uSync 19 needs .NET 11: an Umbraco 18 site got it as the newest, and was not made (1.6.18)
        def found(name, *versions):
            return json.dumps({"searchResult": [{"packages": [{"id": name, "version": version} for version in versions]}]})
        answers = {f"dotnet package search {name} --exact-match --format json": found(name, *versions) for name, versions in (
            ("uSync", ("17.3.3", "18.3.5", "18.3.10", "19.0.0-rc1", "19.0.1")), ("VNS.Umbraco", ("17.5.3", "18.3.3.1", "18.3.3")))}
        for version, usync, vns in (("18.3.3", "18.3.10", "18.3.3.1"), ("19.0.0", "19.0.1", "")):
            with self.subTest(version=version):
                system = Server(tempfile.mkdtemp(), "x").system(answers=answers)
                self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", version, "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
                self.assertIn(f"dotnet add package uSync -v {usync}", system.commands)
                # A step for each package
                self.assertEqual([line for line in system.said if line.startswith("Install ") and ".NET" not in line], ["Install VNS.Umbraco", "Install uSync", "Install VNS.Harbor"])
                # None for it yet: the newest is tried, and it says so
                self.assertIn(f"dotnet add package VNS.Umbraco -v {vns}" if vns else "dotnet add package VNS.Umbraco", system.commands)
                self.assertEqual("No version of VNS.Umbraco was found for Umbraco 19: the newest is tried" in system.said, not vns)

    def test_a_new_umbraco_site_is_connected_to_harbor(self):
        # It said Not connected to Harbor until it was published again
        server = Server(tempfile.mkdtemp(), "x")
        system = server.system(answers={SEARCH: VNS_HARBOR_VERSIONS})
        real = system.run

        def run(*argv, **options):
            if argv[:4] == ("dotnet", "add", "package", "VNS.Harbor"):
                project = server.root / "var/www/x.dk/X.csproj"
                project.write_text(project.read_text().replace("</Project>", '<ItemGroup><PackageReference Include="VNS.Harbor" Version="18.3.3.1" /></ItemGroup></Project>'))
            if argv[:2] == ("systemctl", "enable") or argv[:2] == ("systemctl", "start"):
                started.append((server.root / "var/www/x.dk/_publish/vns-harbor.json").is_file())
            return real(*argv, **options)
        started = []
        system.run = run
        self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", "18.3.1", "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
        found = json.loads((server.root / "var/www/x.dk/_publish/vns-harbor.json").read_text())
        self.assertEqual((found["site"], found["environment"], len(found["token"])), ("x.dk", "main", 64))
        self.assertTrue(all(started), "before it starts")

    def test_umbraco_program_has_the_projects_name(self):
        # The .csproj's name, not the folder's or the address
        server = Server(tempfile.mkdtemp(), "x")
        system = server.system()
        self.assertEqual(main(["site", "create", "shop.dk", "csharp", "umbraco", "18.3.1", "Shop", "www.shop.dk", "_publish", "Release", "n"], system), 0, system.said)
        program = (server.root / "var/www/shop.dk/Program.cs").read_text()
        self.assertIn('.SetApplicationName("Shop")', program)
        self.assertNotIn("CSharpProjectName", program)

    def test_umbraco_13_gets_dotnet_8(self):
        result, system = self.compare("old.dk", "csharp", "umbraco", "13", "Old", "old.dk", "_publish", "Debug", "y", "", "Test")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.new.root / "var/www/old.dk/global.json").is_file())
        self.assertIn("dotnet add package VNS.Umbraco -v 13.0.0", system.commands)
        result = self.old.run_legacy("create_site.sh", "older.dk", "csharp", "umbraco", "13.3.1", "Older", "older.dk", "", "Debug", "n")
        system = self.new.system()
        self.assertEqual(main(["site", "create", "older.dk", "csharp", "umbraco", "13.3.1", "Older", "older.dk", "", "Debug", "n"], system), result.returncode)
        self.assertEqual(system.said[-1], result.stderr.strip())

    def test_umbraco_19_targets_dotnet_11(self):
        # Umbraco 19 needs .NET 11: its project was made for net10.0, and the build failed
        for version, framework in (("19.0.0", "net11.0"), ("18.3.1", "net10.0")):
            with self.subTest(version=version):
                server = Server(tempfile.mkdtemp(), "x")
                system = server.system()
                self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", version, "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
                self.assertIn(f"<TargetFramework>{framework}</TargetFramework>", (server.root / "var/www/x.dk/X.csproj").read_text())
                self.assertTrue(any(line.startswith("bash ") and f"--channel {framework[3:]}" in line for line in system.commands), system.commands)

    def test_the_dotnet_a_site_needs_is_installed_first(self):
        # .NET 10 removed in Server tools, only 8.0 left: an Umbraco 18 site installs .NET 10 before its template
        server = Server(tempfile.mkdtemp(), "x")
        (server.root / "usr/lib/dotnet").mkdir(parents=True)
        (server.root / "usr/lib/dotnet/dotnet").write_text("")
        system = server.system(answers={"/usr/lib/dotnet/dotnet --list-sdks": "8.0.404 [x]",
                                        "/usr/lib/dotnet/dotnet --list-runtimes": "Microsoft.AspNetCore.App 8.0.11 [x]"})
        self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", "18.3.1", "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
        installs = [index for index, line in enumerate(system.commands) if line.startswith("bash ") and "--channel 10.0" in line]
        template = system.commands.index("dotnet new install Umbraco.Templates@18.3.1 --force")
        self.assertTrue(installs and installs[-1] < template, system.commands)
        self.assertIn("Install .NET 10.0 SDK and ASP.NET Core runtime", system.said)

    def test_the_first_dotnet_sets_up_what_the_sites_need(self):
        # A new server: harbor server init installs no .NET, the first site does, with /usr/bin/dotnet and the rest
        server = Server(tempfile.mkdtemp(), "x")
        system = server.system()
        self.assertEqual(main(["site", "create", "x.dk", "csharp", "umbraco", "18.3.1", "X", "x.dk", "_publish", "Release", "n"], system), 0, system.said)
        self.assertEqual(__import__("os").readlink(server.root / "usr/bin/dotnet"), "/usr/lib/dotnet/dotnet")
        self.assertEqual((server.root / "etc/profile.d/dotnet.sh").read_text(), "export DOTNET_ROOT=/usr/lib/dotnet\n")
        self.assertIn("dotnet tool install --tool-path /usr/local/bin dotnet-outdated-tool", system.commands)

    def test_a_dotnet_template(self):
        def template_output(server):
            # The fake dotnet makes nothing: the project the template makes is there already
            (server.root / "var/www/api.dk").mkdir()
            (server.root / "var/www/api.dk/Api.csproj").write_text(PROJECT.format(framework="net10.0"))
        result, system = self.compare("api.dk", "csharp", "empty", "", "Api", "api.dk", "_publish", "Debug", "n", "webapi", "Staging",
                                      make=template_output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Environment=ASPNETCORE_ENVIRONMENT=Staging", (self.new.root / "etc/systemd/system/api.dk.service").read_text())
        # A template that makes no project stops it
        result, system = self.compare("none.dk", "csharp", "empty", "", "None", "none.dk", "_publish", "Debug", "n", "webapi")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(system.said[-1], "Template 'webapi' did not create None.csproj; a runnable C# site project is required.")

    def test_questions(self):
        # Nothing given: every question, in the script's order
        answers = ["n", "blog.dk", "1", ""]
        result, system = self.compare(stdin="\n".join(answers) + "\n", replies=answers)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(system.asked, ["Create an HTTPS certificate? [Y/n]: ", "Enter folder name: ", "Choose [1]: ",
                                        "Enter site URL binding (* = answer any name) [blog.dk]: "])
        # The certificate, the project, the kind, the publish folder, the build and the Umbraco version
        # A new site's defaults are harbor's own (test_new_site_defaults): here the script's are given
        answers = ["", "", "", "_publish", "Release", ""]
        result, system = self.compare("shop.dk", "csharp", "", "", "", "shop.dk", stdin="\n".join(answers) + "\n", replies=answers)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_answering_any_name_and_refusals(self):
        result, system = self.compare("blog.dk", "html", "", "", "", "*", "", "", "n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.new.root / "etc/apache2/sites-enabled/00-vns-default.conf").is_symlink())
        for args in (("other.dk", "html", "", "", "", "*", "", "", "n"), ("x.dk", "ruby", "", "", "", "x.dk", "", "", "n"),
                     ("x.dk", "html", "", "", "", "x.dk", "", "", "maybe"), ("x.dk", "csharp", "umbraco", "", "Bad name", "x.dk", "", "", "n"),
                     ("x.dk", "csharp", "umbraco", "", "X", "x.dk", "bin", "", "n"), ("x.dk", "csharp", "umbraco", "", "X", "x.dk", "", "Fast", "n"),
                     ("x.dk", "csharp", "empty", "", "X", "x.dk", "", "Debug", "n", "bad/name"), ("bad_name", "html", "", "", "", "x.dk", "", "", "n")):
            with self.subTest(args=args):
                result = self.old.run_legacy("create_site.sh", *args)
                system = self.new.system()
                self.assertEqual(main(["site", "create", *args], system), result.returncode, result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(system.said[-1], result.stderr)
                self.assertEqual(*as_migrated(self, comparable(self.new.files()), comparable(self.old.files())))


@NEEDS_BASH_4
class NewSiteDefaultTests(unittest.TestCase):
    def test_new_site_defaults(self):
        """A new site is where development happens: Development, published to _development (asked 2026-11-13)"""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = Server(folder.name, "new")
        system = server.system(replies=[""] * 6)
        self.assertEqual(main(["site", "create", "shop.dk", "csharp", "", "", "", "shop.dk"], system), 0, system.said)
        self.assertIn("Enter local publish folder [_development]: ", system.asked)
        service = (server.root / "etc/systemd/system/shop.dk.service").read_text()
        self.assertIn("Environment=ASPNETCORE_ENVIRONMENT=Development", service)
        self.assertIn("/var/www/shop.dk/_development", service)



class NameCheckTests(unittest.TestCase):
    """New site says a folder name is taken while it is typed (harbor site name-check, 1.0.196)"""

    def test_a_name_a_site_or_an_environment_has(self):
        from pathlib import Path
        from harbor.core.system import RecordingSystem
        from harbor.sites.create import name_problem
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        system = RecordingSystem(root=root)
        self.assertEqual(name_problem(system, "new.example.com"), "")
        # An environment's service only (its folder is in its main site's): taken
        (root / "etc/systemd/system").mkdir(parents=True)
        (root / "etc/systemd/system/test-shop.example.com.service").write_text("[Service]\n")
        self.assertIn("is taken here already: /etc/systemd/system/test-shop.example.com.service", name_problem(system, "test-shop.example.com"))
        (root / "var/www/shop.example.com").mkdir(parents=True)
        self.assertIn("taken", name_problem(system, "shop.example.com"))
        self.assertIn("not a valid", name_problem(system, "not valid"))


if __name__ == "__main__":
    unittest.main()
