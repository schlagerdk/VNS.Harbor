"""NetBird on a server (harbor server netbird): installed, put in an account without its key being seen, and out again"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from harbor.core.system import RecordingSystem, Result, Stop
from harbor.server import netbird

KEY = "A1B2C3D4-0000-4000-8000-ABCDEF012345"
OUT = json.dumps({"daemonStatus": "NeedsLogin", "peers": {"details": None}})
IN = json.dumps({"daemonStatus": "Connected", "netbirdIp": "100.90.0.4/16", "fqdn": "web.netbird.example.com", "management": {"url": "https://api.netbird.io:443", "connected": True, "error": ""},
	"mlkemEnabled": True, "mlkemStrict": False, "peers": {"total": 2, "connected": 1, "details": [
		{"fqdn": "old.netbird.example.com", "netbirdIp": "100.90.0.9", "status": "Idle", "latency": 0},
		{"fqdn": "pc.netbird.example.com", "netbirdIp": "100.90.0.7", "status": "Connected", "connectionType": "P2P", "latency": 12400000}]}})
READ = "timeout 15 netbird status --json"


class Machine(RecordingSystem):
	"""One whose NetBird is in an account once it has been put there, and which sees what is in the key's file"""

	joined, key = False, None

	def run(self, *argv, **options):
		if "up" in argv:
			self.joined = True
			if "--setup-key-file" in argv:
				path = Path(argv[argv.index("--setup-key-file") + 1])
				self.key, self.mode = path.read_text(), path.stat().st_mode & 0o777
		done = super().run(*argv, **options)
		return Result(0, IN if self.joined else OUT) if argv[-2:] == ("status", "--json") else done


class NetbirdTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		(self.root / "etc/apt/sources.list.d").mkdir(parents=True)

	def system(self, kind=RecordingSystem, **answers):
		return kind(root=self.root, answers={"hostname -f": "web.example.com", **answers})

	def test_installed_from_its_own_repository_with_the_key_that_comes_with_harbor(self):
		theirs = self.root / "etc/apt/sources.list.d/netbird.list"
		theirs.write_text("deb …\n")
		system = self.system()
		netbird.install(system)
		system.finished()
		self.assertIn("apt-get install -y netbird", system.commands)
		self.assertFalse(theirs.exists())
		self.assertIn("signed-by=/etc/apt/keyrings/harbor-netbird.asc] https://pkgs.netbird.io/debian stable main", (self.root / netbird.LISTING.lstrip("/")).read_text())
		self.assertIn("BEGIN PGP PUBLIC KEY BLOCK", (self.root / netbird.KEYRING.lstrip("/")).read_text())

	def test_connected_without_the_key_on_the_command_line(self):
		system = self.system(Machine)
		with mock.patch.dict(os.environ, {netbird.KEY_VARIABLE: KEY}):
			netbird.connect(system, "https://netbird.example.com/", "own", "on")
		system.finished()
		self.assertEqual((system.key, system.mode), (KEY, 0o600))
		self.assertFalse([line for line in system.commands if KEY in line])
		line = next(line for line in system.commands if " up " in line)
		for flag in ("--management-url https://netbird.example.com ", "--hostname web", "--disable-dns=true", "--disable-client-routes=true", "--enable-pq-mlkem=true", "--pq-mlkem-strict=false"):
			self.assertIn(flag, line)
		self.assertEqual(netbird.load(system), {"url": "https://netbird.example.com", "routes": "own", "pq": "on"})

	def test_not_moved_to_another_account_unasked(self):
		system = self.system(Machine)
		system.joined = True
		with self.assertRaisesRegex(Stop, "in a NetBird account already"):
			netbird.connect(system, key=KEY)
		self.assertFalse([line for line in system.commands if " up " in line])

	def test_what_it_is_not_given(self):
		for url in ("http://netbird.example.com", "https://netbird.example.com/path", "https://me@example.com", "https://example.com:x", "ftp://x"):
			with self.assertRaises(Stop):
				netbird.server_url(url)
		self.assertEqual(netbird.server_url(""), netbird.CLOUD)
		with self.assertRaisesRegex(Stop, "setup key"):
			netbird.connect(self.system(), key="--config=/x y")
		for routes, pq in (("some", "off"), ("own", "yes")):
			with self.assertRaises(Stop):
				netbird.choices(routes, pq)

	def test_why_it_did_not_connect(self):
		for result, said in ((Result(1, "", "Error: x\nsetup key is invalid\n"), "setup key is invalid"), (Result(124), "in time")):
			with mock.patch.object(RecordingSystem, "run", lambda self, *argv, answer=result, **options: answer):
				with self.assertRaisesRegex(Stop, said):
					netbird.up(self.system(), [])

	def test_what_settings_shows(self):
		found = netbird.status(self.system(**{READ: IN}))
		self.assertEqual((found["joined"], found["address"], found["name"], found["pq"], found["state"]), (True, "100.90.0.4", "web.netbird.example.com", "on", "connected"))
		self.assertEqual([(peer["name"].split(".")[0], peer["connected"], peer["latency"]) for peer in found["peers"]], [("pc", True, 12), ("old", False, 0)])
		found = netbird.status(self.system(**{READ: OUT}))
		self.assertEqual((found["running"], found["joined"], found["peers"]), (True, False, []))
		found = netbird.status(self.system(**{READ: Result(1)}))
		self.assertEqual((found["running"], found["joined"]), (False, False))
		self.assertEqual(netbird.status(self.system(**{"dpkg -s": Result(1)})), {"installed": False})

	def test_removed_leaves_the_account_first(self):
		system = self.system(**{READ: IN})
		netbird.remove(system)
		system.finished()
		self.assertLess(system.commands.index("timeout 30 netbird deregister"), system.commands.index("apt-get remove -y netbird"))
		system = self.system(**{READ: OUT})
		netbird.remove(system)
		self.assertNotIn("timeout 30 netbird deregister", system.commands)


if __name__ == "__main__":
	unittest.main()
