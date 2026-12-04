"""A site renamed here when its name was a mistake (harbor site rename): its folder, service, Apache config,
certificate's folder and Harbor's records follow the new name; its binding stays (harbor/sites/rename.py)"""
from pathlib import Path
import tempfile
import unittest

from harbor.core.system import Result
from harbor.core.templates import Site
from harbor.sites import rename
from tests.harness import Server

CONFIG = """<VirtualHost *:443>
  ServerName shop.example.com
  ServerAlias www.shop.example.com
  # Harbor: who may reach this site (Blocking on its card)
  Use HarborGate shop.example.com
  # Harbor: end of who may reach this site
  DocumentRoot /var/www/shop.example.com/wwwroot
  ProxyPass / http://127.0.0.1:4021/
  SSLEngine On
  SSLCertificateFile /etc/ssl/certs/shop.example.com_ecc/fullchain.cer
  SSLCertificateKeyFile /etc/ssl/certs/shop.example.com_ecc/shop.example.com.key
  ErrorLog /var/log/apache2/shop.example.com-443-error.log
</VirtualHost>
"""
SERVICE = """[Unit]
Description=Running Python site [shop.example.com]

[Service]
WorkingDirectory=/var/www/shop.example.com/app
ExecStart=/var/www/shop.example.com/venv/bin/gunicorn --bind 127.0.0.1:4021 app:app
SyslogIdentifier=shop.example.com
RootDirectory=/var/lib/vns-roots/shop.example.com
ReadWritePaths=/var/www/shop.example.com /var/www/shop.example.com.old
"""


class RenameTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.server = Server(folder.name, "new")
		self.root = self.server.root
		files = {"var/www/shop.example.com/app/app.py": "app = 1\n",
		         "var/www/shop.example.com/venv/bin/gunicorn": "#!/var/www/shop.example.com/venv/bin/python3\nimport gunicorn\n",
		         "etc/apache2/sites-available/shop.example.com.conf": CONFIG,
		         "etc/systemd/system/shop.example.com.service": SERVICE,
		         "etc/ssl/certs/shop.example.com_ecc/fullchain.cer": "cert", "etc/ssl/certs/shop.example.com_ecc/shop.example.com.key": "key",
		         "var/lib/harbor/sites/shop.example.com/site.json": "{}", "var/lib/harbor/sites/shop.example.com/locked.test.json": "{}",
		         "var/lib/harbor/gate/shop.example.com.json": "{}", "var/lib/vns-roots/shop.example.com/.keep": ""}
		for name, text in files.items():
			path = self.root / name
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(text)

	def test_everything_follows_the_new_name_and_the_binding_stays(self):
		system = self.server.system()
		rename.rename_site(system, "shop.example.com", "shop.example.dk")
		self.assertFalse((self.root / "var/www/shop.example.com").exists())
		self.assertEqual((self.root / "var/www/shop.example.dk/app/app.py").read_text(), "app = 1\n")
		self.assertEqual((self.root / "var/www/shop.example.dk/venv/bin/gunicorn").read_text(), "#!/var/www/shop.example.dk/venv/bin/python3\nimport gunicorn\n")
		service = (self.root / "etc/systemd/system/shop.example.dk.service").read_text()
		self.assertFalse((self.root / "etc/systemd/system/shop.example.com.service").exists())
		for line in ("Description=Running Python site [shop.example.dk]", "WorkingDirectory=/var/www/shop.example.dk/app",
		             "ExecStart=/var/www/shop.example.dk/venv/bin/gunicorn --bind 127.0.0.1:4021 app:app", "SyslogIdentifier=shop.example.dk",
		             "RootDirectory=/var/lib/vns-roots/shop.example.dk"):
			self.assertIn(line, service)
		# Another folder that starts with its name is not its own
		self.assertIn("/var/www/shop.example.dk /var/www/shop.example.com.old", service)
		conf = (self.root / "etc/apache2/sites-available/shop.example.dk.conf").read_text()
		self.assertFalse((self.root / "etc/apache2/sites-available/shop.example.com.conf").exists())
		for line in ("ServerName shop.example.com", "ServerAlias www.shop.example.com", "Use HarborGate shop.example.dk",
		             "DocumentRoot /var/www/shop.example.dk/wwwroot", "http://127.0.0.1:4021/",
		             "SSLCertificateFile /etc/ssl/certs/shop.example.dk_ecc/fullchain.cer",
		             "SSLCertificateKeyFile /etc/ssl/certs/shop.example.dk_ecc/shop.example.dk.key",
		             "ErrorLog /var/log/apache2/shop.example.dk-443-error.log"):
			self.assertIn(line, conf)
		self.assertEqual((self.root / "etc/ssl/certs/shop.example.dk_ecc/shop.example.dk.key").read_text(), "key")
		for moved in ("var/lib/harbor/sites/shop.example.dk/locked.test.json", "var/lib/harbor/gate/shop.example.dk.json", "var/lib/vns-roots/shop.example.dk"):
			self.assertTrue((self.root / moved).exists(), moved)
		commands = system.commands
		for command in ("systemctl stop shop.example.com", "systemctl disable shop.example.com", "a2dissite shop.example.com.conf",
		                "systemctl enable shop.example.dk", "a2ensite shop.example.dk.conf", "systemctl start shop.example.dk"):
			self.assertIn(command, commands)
		# acme.sh renews it into its new folder from now on
		self.assertTrue(any(command.startswith("/etc/acmesh/acme.sh") and "--install-cert -d shop.example.com --key-file /etc/ssl/certs/shop.example.dk_ecc/shop.example.dk.key" in command
		                    for command in commands))

	def test_put_back_as_it_was_when_apache_refuses_it(self):
		system = self.server.system(answers={"apache2ctl configtest": Result(1, "", "Syntax error")})
		with self.assertRaises(rename.Stop):
			rename.rename_site(system, "shop.example.com", "shop.example.dk")
		self.assertEqual((self.root / "etc/apache2/sites-available/shop.example.com.conf").read_text(), CONFIG)
		self.assertEqual((self.root / "etc/systemd/system/shop.example.com.service").read_text(), SERVICE)
		self.assertTrue((self.root / "etc/ssl/certs/shop.example.com_ecc/shop.example.com.key").is_file())
		self.assertTrue((self.root / "var/lib/harbor/sites/shop.example.com/site.json").is_file())
		self.assertTrue((self.root / "var/www/shop.example.com/app/app.py").is_file())
		self.assertFalse((self.root / "var/www/shop.example.dk").exists())
		self.assertFalse((self.root / "etc/apache2/sites-available/shop.example.dk.conf").exists())
		self.assertIn("systemctl start shop.example.com", system.commands)

	def test_refused_when_taken_or_with_environments(self):
		(self.root / "var/www/shop.example.dk").mkdir()
		with self.assertRaisesRegex(rename.Stop, "taken"):
			rename.rename_site(self.server.system(), "shop.example.com", "shop.example.dk")
		with self.assertRaisesRegex(rename.Stop, "its name already"):
			rename.rename_site(self.server.system(), "shop.example.com", "shop.example.com")
		with self.assertRaisesRegex(rename.Stop, "Invalid"):
			rename.rename_site(self.server.system(), "shop.example.com", "../etc")
		(self.root / "var/lib/vns-managed").mkdir(parents=True, exist_ok=True)
		(self.root / "var/lib/vns-managed/shop.example.com").write_text("shop.example.org\nother.example.org\n")
		with self.assertRaisesRegex(rename.Stop, "managed from another server"):
			rename.rename_site(self.server.system(), "shop.example.com", "shop.example.net")

	def environment(self):
		"""An environment here in the site's folder (_test), as Harbor makes one"""
		environments = self.root / "var/lib/harbor/sites/shop.example.com/environments"
		environments.mkdir()
		(environments / "test.json").write_text('{"FOLDER": "test-shop.example.com", "BINDING": "test-shop.example.com", "LOCAL_PATH": "/var/www/shop.example.com/_test"}')
		(self.root / "var/www/shop.example.com/_test").mkdir()
		(self.root / "etc/systemd/system/test-shop.example.com.service").write_text(
			"[Unit]\nDescription=Running .NET Core [test-shop.example.com]\n[Service]\nWorkingDirectory=/var/www/shop.example.com/_test\n"
			"SyslogIdentifier=test-shop.example.com\nRootDirectory=/var/lib/vns-roots/test-shop.example.com\n")
		(self.root / "etc/apache2/sites-available/test-shop.example.com.conf").write_text(
			"<VirtualHost *:443>\n  ServerName test-shop.example.com\n  DocumentRoot /var/www/shop.example.com/_test/wwwroot\n  SSLEngine On\n"
			"  SSLCertificateKeyFile /etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.key\n</VirtualHost>\n")
		(self.root / "etc/ssl/certs/test-shop.example.com_ecc").mkdir(parents=True)
		(self.root / "etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.key").write_text("key")

	def test_a_site_with_environments_takes_them_along(self):
		"""A C# site has environments: one in its folder keeps its name, its service and config pointed at the new folder"""
		self.environment()
		system = self.server.system()
		rename.rename_site(system, "shop.example.com", "shop.example.dk")
		self.assertIn("WorkingDirectory=/var/www/shop.example.dk/_test", (self.root / "etc/systemd/system/test-shop.example.com.service").read_text())
		self.assertIn("DocumentRoot /var/www/shop.example.dk/_test/wwwroot", (self.root / "etc/apache2/sites-available/test-shop.example.com.conf").read_text())
		self.assertIn('"LOCAL_PATH": "/var/www/shop.example.dk/_test"', (self.root / "var/lib/harbor/sites/shop.example.dk/environments/test.json").read_text())
		for command in ("systemctl stop test-shop.example.com", "systemctl start test-shop.example.com"):
			self.assertIn(command, system.commands)

	def test_its_binding_follows_when_it_is_its_name(self):
		"""Rename… with Change the binding too: a step of the rename (123 renamed to 111 kept 123 as its binding, as
		Change bindings was to open after it in the browser and did not)"""
		from unittest import mock
		with mock.patch("harbor.sites.bindings.change_binding") as change:
			system = self.server.system()
			rename.rename_site(system, "shop.example.com", "shop.example.dk", binding=True)
		change.assert_called_once_with(system, "shop.example.dk", "shop.example.dk", "www.shop.example.com", yes=True)
		self.assertFalse(any("--install-cert" in command for command in system.commands), "Change bindings issues its certificate")

	def test_its_binding_follows_also_when_it_is_another_name(self):
		"""Change the binding too is asked whatever the binding is (1.0.194): chosen, a binding that was not the site's
		name becomes the new name as well"""
		from unittest import mock
		config = self.root / "etc/apache2/sites-available/shop.example.com.conf"
		config.write_text(config.read_text().replace("ServerName shop.example.com", "ServerName customer.example.net"))
		self.assertIn("ServerName customer.example.net", config.read_text())
		with mock.patch("harbor.sites.bindings.change_binding") as change:
			system = self.server.system()
			rename.rename_site(system, "shop.example.com", "shop.example.dk", binding=True)
		change.assert_called_once_with(system, "shop.example.dk", "shop.example.dk", "www.shop.example.com", yes=True)

	def test_a_binding_that_cannot_change_leaves_the_rename_done(self):
		from unittest import mock
		with mock.patch("harbor.sites.bindings.change_binding", side_effect=rename.Stop("shop.example.dk does not point here")):
			system = self.server.system()
			rename.rename_site(system, "shop.example.com", "shop.example.dk", binding=True)
		self.assertTrue((self.root / "var/www/shop.example.dk").is_dir())
		self.assertTrue(any("does not point here" in line for line in system.said))

	def project(self):
		site = self.root / "var/www/shop.example.com"
		(site / "shop.example.com.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk.Web">\n\t<PropertyGroup>\n\t\t<TargetFramework>net10.0</TargetFramework>\n\t</PropertyGroup>\n</Project>\n')
		(site / "Shop.sln").write_text('Project("{9A19103F}") = "shop.example.com", "shop.example.com.csproj", "{1}"\nEndProject\n')

	def test_its_project_renamed_with_it_keeps_its_namespace(self):
		"""Rename… asks whether the project follows: the dll the build makes then has the new name, and each publish runs it"""
		self.project()
		rename.rename_site(self.server.system(), "shop.example.com", "shop.example.dk", "shop.example.dk")
		site = self.root / "var/www/shop.example.dk"
		self.assertFalse((site / "shop.example.com.csproj").exists())
		self.assertIn("<RootNamespace>shop.example.com</RootNamespace>", (site / "shop.example.dk.csproj").read_text())
		self.assertEqual((site / "Shop.sln").read_text(), 'Project("{9A19103F}") = "shop.example.dk", "shop.example.dk.csproj", "{1}"\nEndProject\n')
		self.assertEqual(rename.root_namespace("mhs.linux-01.vns.dk"), "mhs.linux_01.vns.dk")
		self.assertEqual(rename.root_namespace("409.dk"), "_409.dk")

	def test_only_its_project_renamed(self):
		self.project()
		system = self.server.system()
		self.assertIn("its name already", rename.problem(system, "shop.example.com", "shop.example.com", "shop.example.com"))
		self.assertEqual(rename.problem(system, "shop.example.com", "shop.example.com", "Shop.Web"), "")
		rename.rename_site(system, "shop.example.com", "shop.example.com", "Shop.Web")
		self.assertTrue((self.root / "var/www/shop.example.com/Shop.Web.csproj").is_file())
		self.assertEqual(system.commands, [], "nothing stopped: it runs its old dll until it is published")

	def test_its_project_put_back_when_apache_refuses_it(self):
		self.project()
		system = self.server.system(answers={"apache2ctl configtest": Result(1, "", "Syntax error")})
		with self.assertRaises(rename.Stop):
			rename.rename_site(system, "shop.example.com", "shop.example.dk", "shop.example.dk")
		site = self.root / "var/www/shop.example.com"
		self.assertEqual(sorted(path.name for path in site.glob("*.csproj")), ["shop.example.com.csproj"])
		self.assertNotIn("RootNamespace", (site / "shop.example.com.csproj").read_text())
		self.assertIn('"shop.example.com.csproj"', (site / "Shop.sln").read_text())

	def test_an_environment_here_takes_a_new_name_and_keeps_its_binding_and_folder(self):
		self.environment()
		system = self.server.system()
		self.assertIn("taken", rename.environment_problem(system, "shop.example.com", "test", "shop.example.com"))
		self.assertEqual(rename.environment_problem(system, "shop.example.com", "test", "staging-shop.example.com"), "")
		rename.rename_environment(system, "shop.example.com", "test", "staging-shop.example.com")
		service = (self.root / "etc/systemd/system/staging-shop.example.com.service").read_text()
		self.assertFalse((self.root / "etc/systemd/system/test-shop.example.com.service").exists())
		for line in ("Description=Running .NET Core [staging-shop.example.com]", "WorkingDirectory=/var/www/shop.example.com/_test",
		             "SyslogIdentifier=staging-shop.example.com", "RootDirectory=/var/lib/vns-roots/staging-shop.example.com"):
			self.assertIn(line, service)
		conf = (self.root / "etc/apache2/sites-available/staging-shop.example.com.conf").read_text()
		self.assertIn("ServerName test-shop.example.com", conf)
		self.assertIn("/etc/ssl/certs/staging-shop.example.com_ecc/staging-shop.example.com.key", conf)
		self.assertTrue((self.root / "etc/ssl/certs/staging-shop.example.com_ecc/staging-shop.example.com.key").is_file())
		settings = (self.root / "var/lib/harbor/sites/shop.example.com/environments/test.json").read_text()
		self.assertIn('"FOLDER": "staging-shop.example.com"', settings)
		self.assertIn('"LOCAL_PATH": "/var/www/shop.example.com/_test"', settings)

	def test_a_certificate_acme_keeps_in_its_folder_is_copied_so_it_is_still_renewed(self):
		"""On linux-01 acme.sh keeps test-mhs's certificate in /etc/ssl/certs/<domain>_ecc itself: moved, it no longer
		found it (not a cert name)"""
		self.environment()
		(self.root / "etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.conf").write_text("Le_Domain='test-shop.example.com'\n")
		system = self.server.system()
		rename.rename_environment(system, "shop.example.com", "test", "staging-shop.example.com")
		self.assertTrue((self.root / "etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.key").is_file())
		self.assertFalse((self.root / "etc/ssl/certs/staging-shop.example.com_ecc").exists())
		conf = (self.root / "etc/apache2/sites-available/staging-shop.example.com.conf").read_text()
		self.assertIn("/etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.key", conf)
		self.assertFalse(any("--install-cert" in command for command in system.commands))
		# A folder named after another domain than its files' is not acme.sh's (a copy): it moves with the name
		(self.root / "etc/ssl/certs/other-shop.example.com_ecc").mkdir()
		(self.root / "etc/ssl/certs/other-shop.example.com_ecc/test-shop.example.com.csr.conf").write_text("")
		self.assertFalse(rename.acme_folder(system, "/etc/ssl/certs/other-shop.example.com_ecc"))
		self.assertTrue(rename.acme_folder(system, "/etc/ssl/certs/test-shop.example.com_ecc"))
		# And back: acme.sh's folder is not a name taken
		rename.rename_environment(self.server.system(), "shop.example.com", "test", "test-shop.example.com")
		self.assertIn("/etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.key",
		              (self.root / "etc/apache2/sites-available/test-shop.example.com.conf").read_text())

	def test_an_environment_on_another_server_is_renamed_there(self):
		"""staging-mhs.linux-02.vns.dk had no Rename…: the rename is sent there, and its settings here follow"""
		from unittest import mock
		environments = self.root / "var/lib/harbor/sites/shop.example.com/environments"
		environments.mkdir()
		(environments / "staging.json").write_text('{"FOLDER": "staging-shop.example.com", "BINDING": "staging-shop.example.com", "IP": "10.0.0.5", "USER": "root"}')
		conf = "<VirtualHost *:443>\n  ServerName staging-shop.example.com\n  DocumentRoot /var/www/staging-shop.example.com/wwwroot\n  SSLEngine On\n</VirtualHost>\n"
		sent = []

		def remote(system, environment, command, input=None, check=True, capture=False, tty=False):
			sent.append((command, input))
			if command.startswith("cat ") and command.endswith(".conf"):
				return Result(0, conf, "")
			if command.startswith("cat "):
				return Result(0, "[Service]\nWorkingDirectory=/var/www/staging-shop.example.com\nSyslogIdentifier=staging-shop.example.com\n", "")
			if command.startswith("test -f"):
				return Result(1, "", "")
			return Result(0, "ok\n", "")
		system = self.server.system()
		with mock.patch("harbor.environments.settings.remote_exec", side_effect=remote):
			self.assertEqual(rename.environment_problem(system, "shop.example.com", "staging", "test-shop.example.com"), "")
			rename.rename_environment(system, "shop.example.com", "staging", "test-shop.example.com")
		script = next(text for command, text in sent if command == "bash -s" and text and "REMOTE" not in text and "moved=()" in text)
		self.assertIn("OLD=staging-shop.example.com\nNEW=test-shop.example.com\nMOVE_CERTIFICATE=y", script)
		self.assertIn('"FOLDER": "test-shop.example.com"', (environments / "staging.json").read_text())
		self.assertTrue(any("--install-cert" in command and "test-shop.example.com_ecc" in command for command, _ in sent))

	def test_an_environment_whose_rename_failed_there_keeps_its_name_here(self):
		from unittest import mock
		environments = self.root / "var/lib/harbor/sites/shop.example.com/environments"
		environments.mkdir()
		(environments / "staging.json").write_text('{"FOLDER": "staging-shop.example.com", "BINDING": "staging-shop.example.com", "IP": "10.0.0.5", "USER": "root"}')

		def remote(system, environment, command, input=None, check=True, capture=False, tty=False):
			if command.startswith("cat "):
				return Result(0, "<VirtualHost *:80>\n  ServerName staging-shop.example.com\n</VirtualHost>\n", "")
			if command == "bash -s" and "moved=()" in (input or ""):
				return Result(1, "", "Syntax error")
			return Result(0 if not command.startswith("test") else 1, "ok\n", "")
		with mock.patch("harbor.environments.settings.remote_exec", side_effect=remote), self.assertRaisesRegex(rename.Stop, "runs there as before"):
			rename.rename_environment(self.server.system(), "shop.example.com", "staging", "test-shop.example.com")
		self.assertIn('"FOLDER": "staging-shop.example.com"', (environments / "staging.json").read_text())

	def test_an_environment_put_back_when_apache_refuses_it(self):
		self.environment()
		before = (self.root / "var/lib/harbor/sites/shop.example.com/environments/test.json").read_text()
		system = self.server.system(answers={"apache2ctl configtest": Result(1, "", "Syntax error")})
		with self.assertRaises(rename.Stop):
			rename.rename_environment(system, "shop.example.com", "test", "staging-shop.example.com")
		self.assertEqual((self.root / "var/lib/harbor/sites/shop.example.com/environments/test.json").read_text(), before)
		self.assertTrue((self.root / "etc/systemd/system/test-shop.example.com.service").is_file())
		self.assertTrue((self.root / "etc/ssl/certs/test-shop.example.com_ecc/test-shop.example.com.key").is_file())
		self.assertFalse((self.root / "etc/apache2/sites-available/staging-shop.example.com.conf").exists())

	def test_asked_while_typed_it_says_why_and_changes_nothing(self):
		"""Its Rename… dialog keeps its button off with a name taken: renamed to one, the task failed and the admin
		then showed the other site"""
		(self.root / "var/www/shop.example.dk").mkdir()
		system = self.server.system()
		self.assertEqual(rename.problem(system, "shop.example.com", "shop.example.dk"), "shop.example.dk is taken here already: /var/www/shop.example.dk exists.")
		self.assertEqual(rename.problem(system, "shop.example.com", "shop.example.net"), "")
		self.assertEqual(system.commands, [])
		self.assertTrue((self.root / "var/www/shop.example.com/app/app.py").is_file())


class PublishRunsTheRenamedProjectTests(unittest.TestCase):
	"""A project renamed: each publish starts the dll the build has now, not the one its service or web.config named"""

	def test_windows_web_config(self):
		from harbor.environments.windows_publish import runs_project
		with tempfile.TemporaryDirectory() as folder:
			web_config = Path(folder) / "web.config"
			web_config.write_text('<aspNetCore processPath="dotnet" arguments=".\\Old.Site.dll" hostingModel="inprocess" />\n')
			self.assertTrue(runs_project(web_config, "New.Site"))
			self.assertEqual(web_config.read_text(), '<aspNetCore processPath="dotnet" arguments=".\\New.Site.dll" hostingModel="inprocess" />\n')
			self.assertFalse(runs_project(web_config, "New.Site"))
			web_config.write_text('<aspNetCore processPath=".\\Old.Site.exe" hostingModel="inprocess" />\n')
			self.assertTrue(runs_project(web_config, "New.Site"))
			self.assertIn('processPath=".\\New.Site.exe"', web_config.read_text())

	def test_linux_service_here(self):
		from harbor.sites.tools import run_built_dll
		with tempfile.TemporaryDirectory() as folder:
			server = Server(folder, "new")
			site = Site("shop.example.com")
			(server.root / "etc/systemd/system").mkdir(parents=True, exist_ok=True)
			service = server.root / "etc/systemd/system/shop.example.com.service"
			service.write_text('[Service]\nExecStart=/usr/lib/dotnet/dotnet /var/www/shop.example.com/_publish/old.dll --urls "http://localhost:4005"\n')
			publish = server.root / "var/www/shop.example.com/_publish"
			publish.mkdir(parents=True)
			project = server.root / "var/www/shop.example.com/new.csproj"
			project.write_text("<Project />\n")
			system = server.system()
			run_built_dll(system, site, "/var/www/shop.example.com/_publish", project)
			self.assertIn("old.dll", service.read_text(), "not built yet: it keeps running the one it has")
			(publish / "new.dll").write_text("")
			run_built_dll(system, site, "/var/www/shop.example.com/_publish", project)
			self.assertIn('ExecStart=/usr/lib/dotnet/dotnet /var/www/shop.example.com/_publish/new.dll --urls "http://localhost:4005"', service.read_text())
			self.assertIn("systemctl daemon-reload", system.commands)


if __name__ == "__main__":
	unittest.main()
