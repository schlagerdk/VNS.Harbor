"""Every site's service gets its own process space (PrivatePIDs, systemd 257+): all sites run as www-data, and without
it one could signal another's processes by guessing their ids (1.0.293)"""
import importlib.util
from pathlib import Path
import re
import tempfile
import types
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("private_pids_under_test", ROOT_DIR / "lib/private_pids.py")
private_pids = importlib.util.module_from_spec(spec)
spec.loader.exec_module(private_pids)
SERVICES = ["templates/sites/csharp/service.tpl", "templates/sites/csharp/umbraco/service.tpl", "templates/sites/python/service.tpl",
	"harbor/environments/publish.py"]


class PrivatePidsTests(unittest.TestCase):
	def test_every_service_harbor_writes_has_its_own_process_space(self):
		for path in SERVICES:
			text = (ROOT_DIR / path).read_text()
			with self.subTest(path=path):
				self.assertRegex(text, r"(?m)^ProtectProc=invisible\n(?:.*\n){0,3}PrivatePIDs=yes$")
				self.assertEqual(len(re.findall(r"(?m)^PrivatePIDs=yes$", text)), 1)


class RolloutTests(unittest.TestCase):
	"""Every update gives the sites made before their own process space too, as a drop-in, without restarting them"""
	def services(self, folder):
		folder = Path(folder)
		(folder / "shop.dk.service").write_text("[Service]\nUser=www-data\nRootDirectory=/var/lib/vns-roots/shop.dk\n")
		(folder / "new.dk.service").write_text("[Service]\nRootDirectory=/var/lib/vns-roots/new.dk\nPrivatePIDs=yes\n")
		(folder / "admin.example.com.service").write_text("[Service]\nUser=root\n")
		(folder / "tried.dk.service").write_text("[Service]\nRootDirectory=/var/lib/vns-roots/tried.dk\n")
		(folder / "tried.dk.service.d").mkdir()
		(folder / "tried.dk.service.d" / private_pids.DROP_IN).write_text("[Service]\nPrivatePIDs=yes\n")
		return folder

	def test_only_the_sites_without_it_get_the_drop_in_and_nothing_is_restarted(self):
		with tempfile.TemporaryDirectory() as folder:
			folder = self.services(folder)
			self.assertEqual(private_pids.apply(folder, dry_run=True), ["shop.dk"])
			self.assertFalse((folder / "shop.dk.service.d").exists())
			self.assertEqual(private_pids.apply(folder), ["shop.dk"])
			self.assertIn("PrivatePIDs=yes", (folder / "shop.dk.service.d" / private_pids.DROP_IN).read_text())
			self.assertFalse((folder / "admin.example.com.service.d").exists())
			# The service file itself is not rewritten; a second run changes nothing
			self.assertNotIn("PrivatePIDs", (folder / "shop.dk.service").read_text())
			self.assertEqual(private_pids.apply(folder), [])

	def test_an_older_systemd_is_left_alone_and_only_a_reload_is_run(self):
		asked = []

		def run(command, **kwargs):
			asked.append(command)
			return types.SimpleNamespace(stdout="systemd 255 (255.4-1ubuntu8)\n" if command[-1] == "--version" else "")
		with tempfile.TemporaryDirectory() as folder:
			folder = self.services(folder)
			original = private_pids.SERVICES
			private_pids.SERVICES = folder
			try:
				private_pids.main([], run=run)
				self.assertFalse((folder / "shop.dk.service.d").exists())
				self.assertEqual(asked, [["systemctl", "--version"]])
				asked.clear()
				private_pids.main([], run=lambda command, **kwargs: asked.append(command) or types.SimpleNamespace(stdout="systemd 259 (259.9)\n"))
			finally:
				private_pids.SERVICES = original
			self.assertTrue((folder / "shop.dk.service.d" / private_pids.DROP_IN).is_file())
			self.assertEqual(asked, [["systemctl", "--version"], ["systemctl", "daemon-reload"]])

	def test_every_update_runs_it(self):
		self.assertIn('f"{LIB}/private_pids.py"', (ROOT_DIR / "harbor/install/update.py").read_text())


if __name__ == "__main__":
	unittest.main()
