"""A main site made an environment as it is laid out on a server, and back (harbor/sites/to_environment.py, 1.0.196)"""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from harbor.core.system import RecordingSystem, Result, Stop
from harbor.sites import to_environment

ROOT = "/var/www/shop.example.com"
SERVICE = f"""[Service]
WorkingDirectory={ROOT}/_publish
ExecStart=/usr/lib/dotnet/dotnet {ROOT}/_publish/Shop.dll --urls "http://127.0.0.1:5010"
BindPaths={ROOT}
ReadWritePaths={ROOT}/_publish
"""
CONFIG = f"""<VirtualHost *:80>
  ServerName shop.example.com
  DocumentRoot {ROOT}/_publish/wwwroot
</VirtualHost>
"""


class ToEnvironmentTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		site = self.root / ROOT.lstrip("/")
		(site / "_publish/wwwroot/media").mkdir(parents=True)
		(site / "Shop.csproj").write_text("<Project />")
		(site / "Program.cs").write_text("// source")
		(site / "_publish/Shop.dll").write_text("build")
		(site / "_publish/appsettings.json").write_text("{}")
		(site / "_publish/wwwroot/media/logo.png").write_text("media")
		(self.root / "etc/systemd/system").mkdir(parents=True)
		(self.root / "etc/apache2/sites-available").mkdir(parents=True)
		self.service = self.root / "etc/systemd/system/shop.example.com.service"
		self.config = self.root / "etc/apache2/sites-available/shop.example.com.conf"
		self.service.write_text(SERVICE)
		self.config.write_text(CONFIG)
		(self.root / "var/lib/harbor/sites/shop.example.com").mkdir(parents=True)
		(self.root / "var/lib/harbor/sites/shop.example.com/site.json").write_text("{}")
		self.site = site

	def system(self, **answers):
		def rsync(argv):
			# rsync -aHAX [--delete|--exclude /x/] SOURCE/ DESTINATION/, as rsync copies
			source, destination = Path(argv[-2]), Path(argv[-1])
			left_out = {argv[index + 1].strip("/") for index, word in enumerate(argv) if word == "--exclude"}
			if "--delete" in argv and destination.exists():
				shutil.rmtree(destination)
			shutil.copytree(source, destination, dirs_exist_ok=True, ignore=(lambda folder, names: [name for name in names if name in left_out] if Path(folder) == source else []))
			return ""
		return RecordingSystem(root=self.root, answers={"rsync": rsync, **answers})

	def test_the_publish_folder_becomes_the_site_folder_and_the_project_is_kept(self):
		self.assertEqual(to_environment.problem(self.system(), "shop.example.com"), "")
		system = self.system()
		to_environment.convert(system, "shop.example.com")
		self.assertEqual(sorted(path.name for path in self.site.iterdir()), ["Shop.dll", "appsettings.json", "wwwroot"])
		self.assertEqual((self.site / "wwwroot/media/logo.png").read_text(), "media")
		service = self.service.read_text()
		self.assertIn(f"WorkingDirectory={ROOT}\n", service)
		self.assertIn(f"dotnet {ROOT}/Shop.dll --urls", service)
		self.assertIn(f"ReadWritePaths={ROOT}\n", service)
		self.assertIn(f"DocumentRoot {ROOT}/wwwroot\n", self.config.read_text())
		# Stopped only after the first copy, and started again
		stop = system.commands.index("systemctl stop shop.example.com")
		self.assertLess(next(index for index, line in enumerate(system.commands) if line.startswith("rsync")), stop)
		self.assertIn("systemctl start shop.example.com", system.commands)
		archive = next((self.root / "var/lib/harbor/converted/shop.example.com").iterdir())
		self.assertTrue((archive / "site/Shop.csproj").is_file())
		self.assertTrue((archive / "sites/site.json").is_file())
		self.assertFalse((self.root / "var/lib/harbor/sites/shop.example.com").exists())
		self.assertEqual([path.name for path in (self.root / "var/www").iterdir()], ["shop.example.com"])
		# Now an environment's layout: not again, but back
		self.assertIn("no project", to_environment.problem(self.system(), "shop.example.com"))
		self.assertEqual(to_environment.back_problem(self.system(), "shop.example.com"), "")

	def test_back_puts_the_project_and_the_site_as_it_runs_now_in_its_publish_folder(self):
		to_environment.convert(self.system(), "shop.example.com")
		# Published to as an environment meanwhile: the newer build and media go along
		(self.site / "Shop.dll").write_text("newer build")
		(self.site / "wwwroot/media/new.png").write_text("uploaded")
		to_environment.convert_back(self.system(), "shop.example.com")
		self.assertEqual(sorted(path.name for path in self.site.iterdir()), ["Program.cs", "Shop.csproj", "_publish"])
		self.assertEqual((self.site / "_publish/Shop.dll").read_text(), "newer build")
		self.assertTrue((self.site / "_publish/wwwroot/media/new.png").is_file())
		self.assertEqual(self.service.read_text(), SERVICE)
		self.assertEqual(self.config.read_text(), CONFIG)
		self.assertTrue((self.root / "var/lib/harbor/sites/shop.example.com/site.json").is_file())
		self.assertIn("has a project", to_environment.back_problem(self.system(), "shop.example.com"))

	def test_an_environment_made_a_main_site_of_its_own_with_the_main_sites_project(self):
		"""Remove…, Make it a main site (1.0.196): the main site's project less its build, obj and other environments'
		folders, what the site runs now in _publish, and its own appsettings the project's"""
		(self.site / "Views").mkdir()
		(self.site / "Views/Home.cshtml").write_text("view")
		(self.site / "appsettings.json").write_text('{"main": true}')
		# Taken as an export of one environment takes it: Harbor's package stays, the main site's environments' blocks go
		(self.site / "Shop.csproj").write_text('<Project>\n  <ItemGroup>\n    <PackageReference Include="VNS.Harbor" Version="1.0.0" />\n  </ItemGroup>\n'
											   '  <!-- Exclude _staging from build -->\n  <ItemGroup>\n    <Content Remove="_staging/**" />\n  </ItemGroup>\n</Project>\n')
		(self.site / ".git").mkdir()
		for folder in ("obj", "_staging"):
			(self.site / folder).mkdir()
			(self.site / folder / "x").write_text("not source")
		state = self.root / "var/lib/harbor/sites/shop.example.com"
		(state / "environments").mkdir()
		(state / "environments/staging.json").write_text(json.dumps({"LOCAL_PATH": f"{ROOT}/_staging", "FOLDER": "staging-shop", "BINDING": "s.example.com"}))
		(state / "migrated.json").write_text("{}")
		other = self.root / "var/www/blog.example.com"
		(other / "wwwroot").mkdir(parents=True)
		(other / "Shop.dll").write_text("running build")
		(other / "appsettings.json").write_text('{"own": true}')
		(self.root / "etc/systemd/system/blog.example.com.service").write_text(
			"[Service]\nWorkingDirectory=/var/www/blog.example.com\nExecStart=/usr/lib/dotnet/dotnet /var/www/blog.example.com/Shop.dll\n"
			"BindPaths=/var/www/blog.example.com\nReadWritePaths=/var/www/blog.example.com\n")
		(self.root / "etc/apache2/sites-available/blog.example.com.conf").write_text("  ServerName blog.example.com\n  DocumentRoot /var/www/blog.example.com/wwwroot\n")
		to_environment.from_main(self.system(), "blog.example.com", "shop.example.com")
		self.assertEqual(sorted(path.name for path in other.iterdir()), ["Program.cs", "Shop.csproj", "Views", "_publish", "appsettings.json"])
		self.assertEqual((other / "_publish/Shop.dll").read_text(), "running build")
		project = (other / "Shop.csproj").read_text()
		self.assertIn('Include="VNS.Harbor"', project)
		self.assertNotIn("_staging", project)
		self.assertEqual(list((self.root / "var/lib/harbor/projects").iterdir()), [])
		self.assertEqual((other / "appsettings.json").read_text(), '{"own": true}')
		service = (self.root / "etc/systemd/system/blog.example.com.service").read_text()
		self.assertIn("WorkingDirectory=/var/www/blog.example.com/_publish\n", service)
		self.assertIn("BindPaths=/var/www/blog.example.com\n", service)
		self.assertIn("DocumentRoot /var/www/blog.example.com/_publish/wwwroot", (self.root / "etc/apache2/sites-available/blog.example.com.conf").read_text())
		self.assertEqual(json.loads((self.root / "var/lib/harbor/sites/blog.example.com/migrated.json").read_text())["made_from"], "shop.example.com")

	def test_a_step_that_fails_puts_the_site_back_and_starts_it(self):
		system = self.system(**{"systemctl is-active": "", "apache2ctl configtest": Result(1, "", "Syntax error")})
		with self.assertRaises(Stop):
			to_environment.convert(system, "shop.example.com")
		self.assertTrue((self.site / "Shop.csproj").is_file())
		self.assertEqual(self.service.read_text(), SERVICE)
		self.assertEqual(self.config.read_text(), CONFIG)
		self.assertEqual(system.commands[-1], "systemctl start shop.example.com")
		self.assertEqual([path.name for path in (self.root / "var/www").iterdir()], ["shop.example.com"])

	def test_not_a_site_with_environments_or_one_managed_from_elsewhere(self):
		(self.root / "var/lib/vns-managed").mkdir(parents=True)
		(self.root / "var/lib/vns-managed/shop.example.com").write_text("main\nhost\n")
		self.assertIn("already an environment", to_environment.problem(self.system(), "shop.example.com"))
		(self.root / "var/lib/vns-managed/shop.example.com").unlink()
		(self.root / "var/lib/harbor/sites/shop.example.com/environments").mkdir()
		(self.root / "var/lib/harbor/sites/shop.example.com/environments/prod.json").write_text("{}")
		self.assertIn("has environments", to_environment.problem(self.system(), "shop.example.com"))

	def test_paths_follow_only_the_publish_folder(self):
		self.assertEqual(to_environment.moved_paths(f"Alias /x {ROOT}/_publishing\nDocumentRoot {ROOT}/_publish\n", ROOT, "_publish"),
						 f"Alias /x {ROOT}/_publishing\nDocumentRoot {ROOT}\n")


if __name__ == "__main__":
	unittest.main()
