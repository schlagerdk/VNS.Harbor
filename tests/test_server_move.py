"""harbor servers setup and move: an empty server made a Harbor of its own, or given another server (phase 17)"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.cli import main  # noqa: E402
from harbor.core.system import RecordingSystem, Result  # noqa: E402
from harbor.server import server_move  # noqa: E402

HARBOR = {"python": "3.14.0", "os": "Ubuntu 26.04.1 LTS", "os_id": "ubuntu", "harbor": {"version": "1.0.134", "name": "v1.0.134"},
	"vns": "", "admin": "admin.old.example.com", "own_sites": ["www.example.com"], "public": "", "fqdn": "old"}
EMPTY = {"python": "3.14.0", "os": "Ubuntu 26.04.1 LTS", "os_id": "ubuntu", "harbor": None, "vns": "", "admin": "", "own_sites": [],
	"public": "", "fqdn": "new"}
FACTS = {"os_id": "ubuntu", "version_id": "26.04", "free": 100 * 2**30, "cloud_init": True}
INVENTORY = {**FACTS, "packages": {"apache2": "2.4", "mssql-server": "17.0.5065.9-3", "linux-image-pve": "7", "systemd": "260"},
	"apt": ["/etc/apt/sources.list.d/mssql-server-2025.list", "/usr/share/keyrings/microsoft-prod.gpg"],
	"users": [{"name": "vns-build", "uid": 998, "gid": 998, "gecos": "", "home": "/var/lib/vns-build", "shell": "/usr/sbin/nologin"}],
	"groups": [{"name": "vns-build", "gid": 998, "members": []}], "shadow": {"vns-build": "!"},
	"units": {"www.example.com.service": "enabled", "admin.old.example.com.service": "enabled", "cron.service": "enabled",
		"mssql-server.service": "disabled"},
	"unit_files": ["/etc/systemd/system/www.example.com.service", "/etc/systemd/system/admin.old.example.com.service"],
	"dropins": [], "paths": ["/var/www", "/var/lib/harbor", "/etc/harbor", "/etc/apache2", "/etc/cron.d/vns-health"],
	"data": ["/var/opt/mssql"], "mounts": ["/srv/harbor-sftp/anna/www"], "size": 10 * 2**30, "admin": "admin.old.example.com",
	"host_keys": ["/etc/ssh/ssh_host_ed25519_key", "/etc/ssh/ssh_host_ed25519_key.pub"]}


class MoveTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		servers = {"old": {"host": "10.0.0.19", "user": "root", "port": 22, "member": True},
			"new": {"host": "10.0.0.15", "user": "root", "port": 22}}
		(self.root / "var/lib/harbor").mkdir(parents=True)
		(self.root / "var/lib/harbor/servers.json").write_text(json.dumps(servers))
		(self.root / "etc/harbor/ssh").mkdir(parents=True)
		(self.root / "etc/harbor/ssh/id_ed25519.pub").write_text("ssh-ed25519 AAAAmaster harbor@master\n")
		self.status = {"10.0.0.19": HARBOR, "10.0.0.15": EMPTY}
		self.facts = {"10.0.0.19": INVENTORY, "10.0.0.15": FACTS}
		self.remote = []

	def ssh(self, argv, given):
		"""A server's answer: argv ends with root@host and the command run there"""
		host, command = argv[-2].split("@")[1], argv[-1]
		self.remote.append((host, command, given))
		if command == "python3 -":
			return json.dumps(self.status[host])
		if command.startswith("python3 - "):
			return json.dumps(self.facts[host])
		if command.startswith("python3 -c "):
			code = command
			if "apt-get" in code:
				return json.dumps({"installed": ["apache2", "mssql-server=17.0.5065.9-3"]})
			return json.dumps({"ok": True})
		if "id_ed25519.pub" in command or "print(key(System()))" in command:
			return "ssh-ed25519 AAAAold harbor@old"
		return ""

	def system(self, **answers):
		return RecordingSystem(root=self.root, answers={"ssh": self.ssh, "hostname": "master", **answers})

	def moves(self):
		return json.loads((self.root / "var/lib/harbor/moves.json").read_text())

	def on(self, host):
		return [command for name, command, _ in self.remote if name == host]

	def test_an_empty_server_is_not_set_up_when_it_is_added_to_a_master(self):
		system = self.system()
		from harbor.server import servers
		found = servers.status(system, "new")
		self.assertTrue(found["empty"])
		self.assertFalse(servers.status(system, "old")["empty"])
		with mock.patch("harbor.server.servers.add"), mock.patch("harbor.server.servers.install") as install, \
				mock.patch("harbor.server.master.join") as join:
			self.assertEqual(main(["servers", "add", "new", "10.0.0.15", "--member"], system), 0, system.said)
		install.assert_not_called()
		join.assert_not_called()
		self.assertIn("set it up from its card", system.said[-1])

	def test_start_copies_the_source_and_keeps_the_target_in_standby(self):
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0, system.said)
		self.assertEqual(self.moves()["new"]["from"], "old")
		self.assertEqual(self.moves()["new"]["state"], "copied")
		# The old server's key put on the new one, so the copy goes straight between them
		self.assertTrue(any("AAAAold" in command and "authorized_keys" in command for command in self.on("10.0.0.15")))
		copies = [command for command in self.on("10.0.0.19") if command.startswith("rsync ")]
		self.assertTrue(copies)
		whole = next(command for command in copies if "/var/www" in command)
		self.assertIn("--delete", whole)
		self.assertIn("root@10.0.0.15:/", whole)
		self.assertIn("--exclude=/srv/harbor-sftp/anna/www", whole)
		# No database before finish: it runs on the old server
		self.assertFalse(any("/var/opt/mssql" in command for command in copies))
		# The system's own packages are not installed there; the engine at its version
		packages = next(given for host, command, given in self.remote if host == "10.0.0.15" and command.startswith("python3 -c ") and "apt-get" in command)
		self.assertEqual(sorted(json.loads(packages)["packages"]), ["apache2", "mssql-server"])
		standby = next(command for command in self.on("10.0.0.15") if "standby" in command)
		for name in ("cron.service", "mssql-server.service", "apache2.service", "www.example.com.service"):
			self.assertIn(f"systemctl disable --now {name}", standby)
		self.assertNotIn("ssh", standby.replace("harbor-move", ""))

	def test_start_needs_an_empty_server_of_the_same_release_with_room(self):
		self.status["10.0.0.15"] = HARBOR
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 1)
		self.assertIn("new is not empty", system.said[-1])
		self.status["10.0.0.15"] = EMPTY
		self.facts["10.0.0.15"] = {**FACTS, "version_id": "24.04", "free": 2**30}
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 1)
		self.assertIn("the same release is needed", system.said[-1])
		self.assertIn("GB is needed", system.said[-1])
		self.assertFalse(any(command.startswith("rsync") for command in self.on("10.0.0.19")))

	def test_finish_stops_the_source_copies_the_databases_and_gives_the_host_keys_last(self):
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "finish"], system), 0, system.said)
		self.assertEqual(self.moves()["new"]["state"], "finished")
		stop = next(command for command in self.on("10.0.0.19") if "systemctl stop" in command)
		self.assertIn("www.example.com.service", stop)
		self.assertIn("cron.service", stop)
		# The admin keeps answering on the old server
		self.assertNotIn("admin.old.example.com.service", stop)
		copies = [command for command in self.on("10.0.0.19") if command.startswith("rsync ")]
		self.assertTrue(any("/var/opt/mssql" in command for command in copies))
		self.assertIn("ssh_host_ed25519_key", copies[-1])
		self.assertIn("ssh_host_ed25519_key", self.remote[-1][1])
		self.assertIn("give new its address (10.0.0.19) and name (old)", system.said[-1])
		# Then it is that server: its card is not asked, and Remove does nothing there
		from harbor.server import servers
		self.assertEqual(servers.status(self.system(), "new")["error"], ["it is old now"])
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "remove", "new"], system), 0, system.said)
		self.assertEqual(self.remote, [])
		self.assertNotIn("new", json.loads((self.root / "var/lib/harbor/servers.json").read_text()))
		self.assertNotIn("new", self.moves())

	def test_cancel_starts_what_finish_stopped(self):
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "cancel"], system), 0, system.said)
		self.assertIn("systemctl start", self.on("10.0.0.19")[-1])
		self.assertNotIn("new", self.moves())

	def test_a_failed_last_copy_leaves_the_move_unfinished(self):
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		ssh = self.ssh

		def failing(argv, given):
			if argv[-1].startswith("rsync ") and "/var/opt/mssql" in argv[-1]:
				return Result(12, "", "rsync: connection unexpectedly closed")
			return ssh(argv, given)
		system = RecordingSystem(root=self.root, answers={"ssh": failing, "hostname": "master"})
		self.assertEqual(main(["servers", "move", "new", "finish"], system), 1)
		self.assertIn("connection unexpectedly closed", system.said[-1])
		self.assertEqual(self.moves()["new"]["state"], "copied")

	def test_setup_installs_harbor_and_the_admin_without_the_password_on_a_command_line(self):
		system = self.system()
		with mock.patch("harbor.server.servers.install") as install, mock.patch("harbor.server.master.join") as join, \
				mock.patch.dict(os.environ, {"VNS_ADMIN_PASSWORD": "secret pw"}):
			self.assertEqual(main(["servers", "setup", "new", "--binding", "admin.new.example.com", "--member"], system), 0, system.said)
		install.assert_called_once()
		join.assert_called_once()
		self.assertTrue(any(command.endswith("harbor server init") for command in self.on("10.0.0.15")))
		admin = next((command, given) for host, command, given in self.remote if "admin install" in command)
		self.assertIn("admin.new.example.com", admin[0])
		self.assertNotIn("secret pw", " ".join(system.commands))
		self.assertEqual(admin[1], "secret pw")

	def test_the_system_is_left_out(self):
		packages = {"linux-image-6": "1", "cloud-init": "1", "systemd": "1", "openssh-server": "1", "postgresql-17": "17.2", "samba": "4"}
		kept = {name for name in packages if server_move.ENGINES.fullmatch(name) or not server_move.SYSTEM_PACKAGES.fullmatch(name)}
		self.assertEqual(kept, {"postgresql-17", "samba"})
		import re
		for name in ("ssh.service", "sshd.service", "systemd-networkd.service", "cloud-init.service", "getty@.service"):
			self.assertTrue(re.match(server_move.SYSTEM_UNITS, name), name)
		self.assertFalse(re.match(server_move.SYSTEM_UNITS, "www.example.com.service"))


if __name__ == "__main__":
	unittest.main()
