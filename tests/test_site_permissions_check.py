"""Fix permissions is shown only when it has something to fix (lib/site_permissions.py needs_fixing, 1.0.92)"""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("site_permissions", ROOT / "lib/site_permissions.py")
permissions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(permissions)


class NeedsFixingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.web = Path(folder.name) / "www"
        self.site = self.web / "shop.dk"
        (self.site / "wwwroot").mkdir(parents=True)
        (self.site / "wwwroot/a.txt").write_text("x")
        self.service = Path(folder.name) / "none.service"
        self.addCleanup(os.chmod, self.site / "wwwroot", 0o755)

    def check(self, uid=None, gid=None):
        return permissions.needs_fixing(self.site, self.service, os.getuid() if uid is None else uid, os.getgid() if gid is None else gid, self.web)

    def test_nothing_to_fix_when_every_file_is_its_owners_and_readable(self):
        os.chmod(self.site / "wwwroot/a.txt", 0o644)
        self.assertIsNone(self.check(), "a mode publish leaves (644) is not counted")

    def test_a_file_of_another_owner_or_one_it_cannot_read_needs_fixing(self):
        self.assertEqual(self.check(uid=os.getuid() + 1), str(self.site.resolve()))
        os.chmod(self.site / "wwwroot", 0o600)
        self.assertEqual(self.check(), str(self.site.resolve() / "wwwroot"))

    def test_its_group_and_vns_harbor_json_are_left_out(self):
        """A site's folder may be its builds' group (vns-build); vns-harbor.json stays root:www-data, as Harbor writes it"""
        self.assertIsNone(self.check(gid=os.getgid() + 1))
        (self.site / "vns-harbor.json").write_text("{}")
        os.chmod(self.site / "vns-harbor.json", 0o000)
        self.addCleanup(os.chmod, self.site / "vns-harbor.json", 0o644)
        self.assertIsNone(self.check())

    def test_scripts_are_left_out_as_fixing_leaves_them(self):
        (self.site / "scripts").mkdir()
        (self.site / "scripts/run.sh").write_text("")
        os.chmod(self.site / "scripts/run.sh", 0o000)
        self.addCleanup(os.chmod, self.site / "scripts/run.sh", 0o644)
        self.assertIsNone(self.check())


    def test_an_html_site_holding_an_app_not_converted_yet_is_told(self):
        """dl.502.dk (an app/ folder, no service) could not be told, and showed Fix permissions with nothing to fix"""
        (self.site / "app").mkdir()
        (self.site / "app/app.py").write_text("")
        self.assertEqual(permissions.content_folder(self.site, self.service, self.web), self.site.resolve())
        self.assertIsNone(self.check())


    def test_a_python_site_is_its_whole_folder(self):
        """dl.502.dk runs from app/: a folder of root's in its upload/ was never looked at"""
        (self.site / "app").mkdir()
        (self.site / "upload").mkdir()
        self.service.write_text(f"[Service]\nWorkingDirectory={self.site}/app\nExecStart={self.site}/venv/bin/gunicorn --bind 127.0.0.1:4003 app:app\n")
        self.assertEqual(permissions.content_folder(self.site, self.service, self.web), self.site.resolve())
        # A C# site's runs from its publish folder as before
        self.service.write_text(f"[Service]\nWorkingDirectory={self.site}/app\nExecStart=/usr/lib/dotnet/dotnet {self.site}/app/shop.dll\n")
        self.assertEqual(permissions.content_folder(self.site, self.service, self.web), (self.site / "app").resolve())


class ProjectEntriesTests(unittest.TestCase):
    """A C# site's project is www-data's too (its .cs and .csproj were root's alone, and could not be changed over a
    Samba share as www-data): not its build output, Harbor's own files or its content folder, fixed as content"""
    def test_the_project_without_what_is_not_its_own(self):
        with tempfile.TemporaryDirectory() as folder:
            site = Path(folder).resolve() / "shop.dk"
            for name in ("_publish/wwwroot", "obj", "bin", "scripts", ".git", "Views", "wwwroot/css"):
                (site / name).mkdir(parents=True)
            # Two other environments' publish folders here: one left out of the build, one with a build in it
            for name in ("_staging", "_test"):
                (site / name).mkdir()
            (site / "_test/shop.dk.runtimeconfig.json").write_text("{}")
            for name in ("Program.cs", "Views/Home.cshtml", "wwwroot/css/site.css", ".env", "vns-harbor.json",
                         "obj/project.assets.json", "bin/x.dll", "_publish/shop.dk.dll", "scripts/run.sh"):
                (site / name).write_text("")
            (site / "shop.dk.csproj").write_text('<Project>\n  <ItemGroup>\n    <Compile Remove="_staging/**" />\n  </ItemGroup>\n</Project>\n')
            found = {str(path.relative_to(site)) for path in permissions.project_entries(site, site / "_publish")}
            self.assertEqual(found, {".", "shop.dk.csproj", "Program.cs", "Views", "Views/Home.cshtml", "wwwroot", "wwwroot/css", "wwwroot/css/site.css"})
            # No project, or the site's folder its content folder: nothing more than its content
            self.assertEqual(list(permissions.project_entries(site, site)), [])
            (site / "shop.dk.csproj").unlink()
            self.assertEqual(list(permissions.project_entries(site, site / "_publish")), [])


if __name__ == "__main__":
    unittest.main()
