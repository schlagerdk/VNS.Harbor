"""harbor servers setup and move: an empty server made a Harbor of its own, or given another server (phase 17)"""
import json
import os
from pathlib import Path
import subprocess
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
	"host_keys": ["/etc/ssh/ssh_host_ed25519_key", "/etc/ssh/ssh_host_ed25519_key.pub"], "hosts": ["10.0.0.21 sql-01"]}


class MoveCase(unittest.TestCase):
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


class MoveTests(MoveCase):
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
		# Health's open alerts were the old server's: the new one's own sample says what is wrong there
		self.assertTrue(any(host == "10.0.0.15" and command == "rm -f /var/lib/harbor/health/alerts.json" for host, command, _ in self.remote))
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
		# The old server's own names in /etc/hosts go to the new one
		take_over = next(json.loads(given) for host, command, given in self.remote if host == "10.0.0.15" and "standby" in command and given)
		self.assertEqual(take_over["hosts"], ["10.0.0.21 sql-01"])
		# Then it is that server: its card is not asked, and Remove does nothing there
		from harbor.server import servers
		self.assertEqual(servers.status(self.system(), "new")["error"], ["it is old now"])
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "remove", "new"], system), 0, system.said)
		self.assertEqual(self.remote, [])
		self.assertNotIn("new", json.loads((self.root / "var/lib/harbor/servers.json").read_text()))
		self.assertNotIn("new", self.moves())

	def test_a_changed_host_key_is_trusted_here_and_where_the_copy_comes_from(self):
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		(self.root / "etc/harbor/ssh/known_hosts").write_text("10.0.0.15 ssh-ed25519 AAAAold\n")
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "trust-key", "new"], system), 0, system.said)
		self.assertIn("ssh-keygen -f \"$f\" -R 10.0.0.15", self.on("10.0.0.19")[0])
		self.assertTrue(any(command.startswith("ssh-keygen") and "-R 10.0.0.15" in command for command in system.commands))
		# Started fresh, the copy keeps its host keys from the start: cloud-init makes none when its settings change
		self.remote.clear()
		forget = mock.patch.object(server_move, "moves", return_value={})
		with forget:
			main(["servers", "move", "new", "start", "--from", "old"], self.system())
		self.assertTrue(any("99-harbor-host-keys.cfg" in command for command in self.on("10.0.0.15")))

	def test_finish_stops_nothing_when_apache_would_not_start_on_the_target(self):
		"""harbor-gate was not copied: Apache on the new server refused its configs, seen only after the switch"""
		self.assertIn("/usr/local/sbin/harbor-gate", server_move.FILES)
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		self.remote.clear()
		ssh = self.ssh
		system = self.system(ssh=lambda argv, given: Result(1, "RewriteMap: file for map harborgate not found\n", "")
			if "apache2ctl configtest" in argv[-1] else ssh(argv, given))
		self.assertEqual(main(["servers", "move", "new", "finish"], system), 1)
		self.assertIn("harborgate not found", system.said[-1])
		self.assertFalse(any("systemctl stop" in command for command in self.on("10.0.0.19")))
		self.assertEqual(self.moves()["new"]["state"], "copied")

	def test_what_harbor_installs_outside_packages_is_copied(self):
		"""rclone was not: a server moved to a new one no longer reached its Windows servers"""
		from harbor.server import init
		from harbor.sites import gate
		for path in ("/usr/bin/rclone", gate.WRAPPER, init.THREADS_SYSCTL, init.THREADS_SYSTEMD, init.NO_WWW_HTML):
			self.assertIn(path, server_move.FILES)

	def test_the_running_one_is_found_where_two_have_the_address(self):
		from harbor.server import proxmox
		listed = [{"type": "lxc", "vmid": 300, "node": "pve02", "status": "stopped"}, {"type": "qemu", "vmid": 201, "node": "pve03", "status": "running"}]
		configs = {"300": {"net0": "ip=10.0.0.19/24"}, "201": {"ipconfig0": "ip=10.0.0.19/24"}}
		with mock.patch.object(proxmox, "resources", return_value=listed), \
				mock.patch.object(proxmox, "call", side_effect=lambda settings, method, path, **_: configs[path.split("/")[4]]):
			self.assertEqual(proxmox.find_guest({}, "10.0.0.19")["vmid"], 201)

	def test_finish_stops_when_the_source_is_the_target_itself(self):
		"""The new server given the old one's address too soon: what answers there is itself, and nothing is stopped or copied"""
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		self.facts["10.0.0.19"] = {**INVENTORY, "machine_id": "same"}
		self.facts["10.0.0.15"] = {**FACTS, "machine_id": "same"}
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "finish"], system), 1)
		self.assertIn("is new itself", system.said[-1])
		self.assertFalse(any("systemctl stop" in command or command.startswith("rsync") for _, command, _ in self.remote))
		self.assertEqual(self.moves()["new"]["state"], "copied")

	def test_switch_over_through_proxmox(self):
		"""After Finish: the old container shut down and kept from starting, the VM given its address and name and restarted,
		waited for until it answers there as the old one, and its own name taken out of Servers"""
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		main(["servers", "move", "new", "finish"], self.system())
		(self.root / "etc/harbor/secrets").mkdir(parents=True, exist_ok=True)
		(self.root / "etc/harbor/secrets/proxmox.json").write_text(json.dumps({"host": "pve01", "port": 8006, "token_id": "harbor@pve!harbor",
			"secret": "0b9e3c1a-1111-2222-3333-444455556666", "fingerprint": "AA"}))
		self.facts["10.0.0.15"] = {**FACTS, "machine_id": "vm-id"}
		calls = []

		class Fake:
			def request(self, method, path, body=None):
				calls.append((method, path, body))
				data = None
				if path == "/cluster/resources?type=vm":
					data = [{"type": "lxc", "vmid": 300, "node": "pve02", "name": "old", "status": "running"},
						{"type": "qemu", "vmid": 201, "node": "pve03", "name": "new", "status": "running"}]
				elif path == "/nodes/pve02/lxc/300/config" and method == "GET":
					data = {"net0": "name=eth0,bridge=vmbr1,gw=10.0.0.1,ip=10.0.0.19/24,tag=3,type=veth"}
				elif path == "/nodes/pve03/qemu/201/config" and method == "GET":
					data = {"ipconfig0": "ip=10.0.0.15/24,gw=10.0.0.1"}
				elif path.endswith("/status/shutdown") or path.endswith("/status/reboot"):
					data = "UPID:task"
				elif "/tasks/" in path:
					data = {"status": "stopped", "exitstatus": "OK"}
				return 200, "OK", json.dumps({"data": data})
		ssh = self.ssh

		def answering(argv, given):
			if "boot-finished && cat /etc/machine-id" in argv[-1]:
				return "vm-id"
			if "list-units --state=failed" in argv[-1]:
				# What ran on the old server is asked by name; a unit that is only enabled is not
				self.assertIn("systemctl is-active --quiet admin.old.example.com.service", argv[-1])
				self.assertNotIn("list-unit-files", argv[-1])
				return "failed:smbd.service\ndown:admin.old.example.com.service"
			return ssh(argv, given)
		system = RecordingSystem(root=self.root, answers={"ssh": answering, "hostname": "master"})
		from harbor.server import proxmox
		with mock.patch.object(proxmox, "Connection", lambda settings, timeout=30: Fake()):
			self.assertEqual(main(["servers", "move", "new", "switch"], system), 0, system.said)
		self.assertIn(("PUT", "/nodes/pve02/lxc/300/config", {"onboot": 0}), calls)
		self.assertIn(("POST", "/nodes/pve02/lxc/300/status/shutdown", {"timeout": 120, "forceStop": 1}), calls)
		self.assertIn(("PUT", "/nodes/pve03/qemu/201/config", {"name": "old", "ipconfig0": "ip=10.0.0.19/24,gw=10.0.0.1", "onboot": 1}), calls)
		self.assertIn(("PUT", "/nodes/pve03/qemu/201/cloudinit", {}), calls)
		# The old one is shut down before the new one takes its address
		order = [path for _, path, _ in calls]
		self.assertLess(order.index("/nodes/pve02/lxc/300/status/shutdown"), order.index("/nodes/pve03/qemu/201/cloudinit"))
		self.assertIn("Failed on old: smbd.service", system.said)
		self.assertIn("Not running on old, though they ran on the old server: admin.old.example.com.service", system.said)
		# The new VM's initrd without network before it is given the address: it takes it at its first restart
		self.assertTrue(any(host == "10.0.0.15" and "90-harbor-no-network.conf" in command for host, command, _ in self.remote))
		self.assertNotIn("new", json.loads((self.root / "var/lib/harbor/servers.json").read_text()))
		self.assertNotIn("new", self.moves())

	def own_switch(self, refuse=()):
		"""The server Harbor runs on, its move finished, and Proxmox as it answers: refuse has the calls it says no to"""
		(self.root / "var/lib/harbor/moves.json").write_text(json.dumps({"new": {"from": "this", "state": "finished", "finished": "now"}}))
		(self.root / "etc/harbor/secrets").mkdir(parents=True, exist_ok=True)
		(self.root / "etc/harbor/secrets/proxmox.json").write_text(json.dumps({"host": "pve01", "port": 8006, "token_id": "harbor@pve!harbor",
			"secret": "0b9e3c1a-1111-2222-3333-444455556666", "fingerprint": "AA"}))
		self.facts["10.0.0.15"] = {**FACTS, "machine_id": "vm-id"}
		calls, runs = [], {"300": True, "201": True}

		class Fake:
			def request(self, method, path, body=None):
				calls.append((method, path, body))
				if (method, path) in refuse:
					return 500, "Refused", json.dumps({"message": "refused"})
				data = None
				if path == "/cluster/resources?type=vm":
					data = [{"type": "lxc", "vmid": 300, "node": "pve02", "name": "old", "status": "running"},
						{"type": "qemu", "vmid": 201, "node": "pve03", "name": "new", "status": "running"}]
				elif path == "/nodes/pve02/lxc/300/config" and method == "GET":
					data = {"net0": "name=eth0,gw=10.0.0.1,ip=10.0.0.19/24", "onboot": 1}
				elif path == "/nodes/pve03/qemu/201/config" and method == "GET":
					data = {"ipconfig0": "ip=10.0.0.15/24,gw=10.0.0.1"}
				elif path.endswith("/status/current"):
					data = {"status": "running" if runs[path.split("/")[4]] else "stopped"}
				elif path.endswith("/status/shutdown"):
					runs["300"] = False
					data = "UPID:task"
				elif path.endswith("/status/reboot"):
					data = "UPID:task"
				elif "/tasks/" in path:
					data = {"status": "stopped", "exitstatus": "OK"}
				return 200, "OK", json.dumps({"data": data})
		from harbor.server import proxmox
		patch = mock.patch.object(proxmox, "Connection", lambda settings, timeout=30: Fake())
		patch.start()
		self.addCleanup(patch.stop)
		return calls

	def hand_over(self, drive=None, fails=""):
		ssh = self.ssh

		def answering(argv, given):
			if given == server_move.DRIVE:
				return json.dumps(drive or {"ready": True, "seen": True})
			answer = ssh(argv, given)
			return Result(1, "", "no such unit") if fails and fails in argv[-1] else answer
		system = RecordingSystem(root=self.root, answers={"ssh": answering, "hostname": "old", "hostname -I": "172.17.0.1 10.0.0.19 fe80::1"})
		return system, main(["servers", "move", "new", "switch"], system)

	PLACE = ("PUT", "/nodes/pve03/qemu/201/config", {"name": "old", "ipconfig0": "ip=10.0.0.19/24,gw=10.0.0.1", "onboot": 1})
	OWN_PLACE = ("PUT", "/nodes/pve03/qemu/201/config", {"name": "new", "ipconfig0": "ip=10.0.0.15/24,gw=10.0.0.1", "onboot": 1})
	DRIVE_MADE = ("PUT", "/nodes/pve03/qemu/201/cloudinit", {})
	SHUTDOWN = ("POST", "/nodes/pve02/lxc/300/status/shutdown", {"timeout": 120, "forceStop": 1})

	def changes(self, calls):
		return [call for call in calls if call[0] != "GET"]

	def test_the_server_harbor_runs_on_gives_its_place_and_is_shut_down_last(self):
		"""All that needs Proxmox is done from here: the new VM may not reach it (a firewall that knows the old address)"""
		calls = self.own_switch()
		system, code = self.hand_over()
		self.assertEqual(code, 0, system.said)
		self.assertEqual(self.changes(calls), [self.PLACE, self.DRIVE_MADE])
		self.assertTrue(any("systemd-run" in command and "harbor-move/switch.py" in command for command in self.on("10.0.0.15")))
		self.assertTrue(any(command.startswith("systemd-run") and command.endswith("servers move new take-over") for command in system.commands))
		# Nothing about Proxmox is sent to it
		self.assertFalse(any("0b9e3c1a" in str(given) or "proxmox.json" in command for _, command, given in self.remote))
		# Where this server is started again, the last copy is made again before the next try
		self.assertEqual((self.moves()["new"]["state"], self.moves()["new"]["halfway"]), ("copied", True))
		calls.clear()
		self.assertEqual(main(["servers", "move", "new", "take-over"], self.system()), 0)
		self.assertEqual(self.changes(calls), [("PUT", "/nodes/pve02/lxc/300/config", {"onboot": 0}), self.SHUTDOWN])
		# Once only
		self.assertEqual(main(["servers", "move", "new", "take-over"], self.system()), 1)

	def test_a_switch_that_cannot_begin_is_put_back(self):
		for given in ({"drive": {"ready": False, "seen": True}}, {"drive": {"ready": True, "seen": False}}, {"fails": "systemd-run"}):
			with self.subTest(given=given):
				self.setUp()
				calls = self.own_switch()
				system, code = self.hand_over(**given)
				self.assertEqual(code, 1)
				self.assertNotIn(self.SHUTDOWN, calls)
				self.assertEqual(self.changes(calls)[-3:], [self.OWN_PLACE, self.DRIVE_MADE, ("PUT", "/nodes/pve02/lxc/300/config", {"onboot": 1})])
				self.assertEqual(self.moves()["new"]["state"], "finished")

	def test_a_shutdown_proxmox_refuses_is_put_back(self):
		calls = self.own_switch([self.SHUTDOWN[:2]])
		self.hand_over()
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "take-over"], system), 1)
		self.assertIn("refused", system.said[-1])
		self.assertIn(self.OWN_PLACE, calls)
		self.assertTrue(any("systemctl stop harbor-switch-over" in command for command in self.on("10.0.0.15")))
		self.assertEqual(self.moves()["new"]["state"], "finished")

	def test_the_new_server_restarts_once_the_old_one_is_gone(self):
		"""The script run there, with programs of its own: the old one answers twice, then not"""
		programs = self.root / "bin"
		programs.mkdir()
		(programs / "ping").write_text(f'#!/bin/sh\necho x >> "{self.root}/pings"\n[ $(wc -l < "{self.root}/pings") -le 2 ]\n')
		(programs / "systemctl").write_text(f'#!/bin/sh\necho "$@" > "{self.root}/restarted"\n')
		for program in programs.iterdir():
			program.chmod(0o755)
		servers = self.root / "var/lib/harbor/servers.json"
		(self.root / "job").write_text(json.dumps({"target": "new", "label": "old", "address": "10.0.0.19", "host": "10.0.0.15", "port": 22,
			"state": [str(servers), str(self.root / "missing.json")], "known_hosts": []}))
		code = server_move.WAIT_AND_RESTART.replace("time.sleep(1)", "pass")
		result = subprocess.run([sys.executable, "-c", code, str(self.root / "job")], capture_output=True, text=True,
			env={**os.environ, "PATH": f"{programs}:{os.environ['PATH']}"})
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual((self.root / "restarted").read_text().strip(), "reboot")
		self.assertEqual(len((self.root / "pings").read_text().split()), 7)
		self.assertEqual(list(json.loads(servers.read_text())), ["old"])

	def test_switch_over_needs_a_finished_move_and_proxmox(self):
		main(["servers", "move", "new", "start", "--from", "old"], self.system())
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "switch"], system), 1)
		self.assertIn("Finish first", system.said[-1])
		main(["servers", "move", "new", "finish"], self.system())
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "switch"], system), 1)
		self.assertIn("No Proxmox cluster is connected", system.said[-1])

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
		# The card says the old server's sites were stopped: Finish again or Cancel move
		self.assertTrue(self.moves()["new"]["halfway"])

	def test_setup_installs_harbor_and_the_admin_without_the_password_on_a_command_line(self):
		system = self.system()
		with mock.patch("harbor.server.servers.install") as install, mock.patch("harbor.server.master.join") as join, \
				mock.patch.dict(os.environ, {"VNS_ADMIN_PASSWORD": "secret pw"}):
			self.assertEqual(main(["servers", "setup", "new", "--binding", "admin.new.example.com", "--member"], system), 0, system.said)
		# Not brought up to it before the server is set up: there is no Apache yet
		install.assert_called_once()
		self.assertEqual(install.call_args.kwargs, {"after_update": False})
		join.assert_called_once()
		self.assertTrue(any(command.endswith("harbor server init") for command in self.on("10.0.0.15")))
		admin = next((command, given) for host, command, given in self.remote if "admin install" in command)
		self.assertIn("admin.new.example.com", admin[0])
		self.assertNotIn("secret pw", " ".join(system.commands))
		self.assertEqual(admin[1], "secret pw")

	def test_the_copy_tells_how_far_it_has_come(self):
		ssh = self.ssh

		def copying(argv, given):
			if argv[-1].startswith("rsync ") and "--info=progress2" in argv[-1]:
				return "  1,073,741,824  45%   48.12MB/s    0:01:23\r  2,147,483,648 100%   50.00MB/s    0:00:41 (xfr#9, to-chk=0/9)\n"
			return ssh(argv, given)
		system = RecordingSystem(root=self.root, answers={"ssh": copying, "hostname": "master"})
		with mock.patch.object(server_move.time, "monotonic", side_effect=[10.0, 20.0, 30.0, 40.0]):
			self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0, system.said)
		details = [text for kind, text in system.events if kind == "detail"]
		self.assertEqual(details, ["1.0 GB copied · 45 % · 48.12 MB/s", "2.0 GB copied · 100 % · 50.00 MB/s"])

	def test_a_program_s_lines_are_read_as_they_come(self):
		from harbor.core.system import System
		seen = []
		result = System().stream("sh", "-c", "printf 'one\\rtwo\\nthree\\n'; echo oops >&2; exit 3", on_line=seen.append)
		self.assertEqual(seen, ["one", "two", "three", "oops"])
		self.assertEqual(result.returncode, 3)
		self.assertIn("oops", result.stderr)

	def test_the_system_is_left_out(self):
		packages = {"linux-image-6": "1", "cloud-init": "1", "systemd": "1", "openssh-server": "1", "postgresql-17": "17.2", "samba": "4"}
		kept = {name for name in packages if server_move.ENGINES.fullmatch(name) or not server_move.SYSTEM_PACKAGES.fullmatch(name)}
		self.assertEqual(kept, {"postgresql-17", "samba"})
		import re
		for name in ("ssh.service", "sshd.service", "systemd-networkd.service", "cloud-init.service", "getty@.service"):
			self.assertTrue(re.match(server_move.SYSTEM_UNITS, name), name)
		self.assertFalse(re.match(server_move.SYSTEM_UNITS, "www.example.com.service"))


class BesideHarborTests(MoveCase):
	"""A server moved had a program of its own in /opt: its unit was copied, the program was not, and it was lost"""
	APP = {**INVENTORY, "units": {**INVENTORY["units"], "example.service": "enabled"},
		"unit_files": [*INVENTORY["unit_files"], "/etc/systemd/system/example.service"]}

	def facts_of(self, files, owned=(), mounts=""):
		"""FACTS run on a made-up server: its files in a folder of the test's, what dpkg owns given"""
		import builtins
		import contextlib
		import glob
		import io
		root = os.path.realpath(tempfile.mkdtemp(dir=self.root))
		for name, text in {**files, "/proc/self/mountinfo": mounts}.items():
			path = Path(root + name)
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(text)

		def there(path):
			return root + path if isinstance(path, str) and path.startswith("/") and not path.startswith(root) else path

		def mapped(call, back=False):
			def run(path, *args, **kwargs):
				answer = call(there(path), *args, **kwargs)
				return answer.removeprefix(root) if back else answer
			return run

		def run(argv, **_):
			out = "".join(f"package: {path}\n" for path in argv[2:] if path in owned) if list(argv[:2]) == ["dpkg-query", "-S"] else ""
			return subprocess.CompletedProcess(argv, 0, out, "")
		patches = [mock.patch.object(os, "listdir", mapped(os.listdir)), mock.patch.object(builtins, "open", mapped(open)),
			mock.patch.object(os.path, "realpath", mapped(os.path.realpath, back=True)), mock.patch.object(subprocess, "run", run),
			mock.patch.object(glob, "glob", lambda pattern, real=glob.glob: [path.removeprefix(root) for path in real(there(pattern))]),
			mock.patch.object(sys, "argv", ["-", json.dumps({"inventory": True, "paths": ["/var/www", "/opt/harbor"], "system_units": server_move.SYSTEM_UNITS})])]
		patches += [mock.patch.object(os.path, name, mapped(getattr(os.path, name))) for name in ("isdir", "isfile", "islink", "exists", "lexists")]
		said = io.StringIO()
		with contextlib.ExitStack() as stack:
			for patch in patches:
				stack.enter_context(patch)
			with contextlib.redirect_stdout(said):
				exec(compile(server_move.FACTS, "FACTS", "exec"), {})
		return json.loads(said.getvalue())

	def test_what_was_put_there_by_hand_is_found(self):
		unit = ("[Service]\nWorkingDirectory=/opt/example\nEnvironmentFile=-/etc/example/app.env\n"
			"ExecStart=/opt/example/.venv/bin/uvicorn main:app --db=/var/lib/example/app.db --hosts /etc/hosts\n")
		found = self.facts_of({"/opt/example/.venv/bin/uvicorn": "", "/opt/harbor/current": "", "/opt/mssql/bin/sqlservr": "", "/etc/example/app.env": "",
			"/etc/hosts": "", "/var/lib/example/app.db": "", "/var/www/www.example.com/x": "", "/usr/local/bin/tool": "", "/usr/bin/python3": "",
			"/data/files/x": "", "/data/disk/x": "", "/root/job.sh": "", "/var/spool/cron/crontabs/anna": "", "/etc/cron.d/example": "", "/etc/cron.d/e2scrub_all": "",
			"/etc/systemd/system/example.service": unit}, owned=("/opt/mssql", "/etc/cron.d/e2scrub_all"),
			mounts="36 25 8:16 / /data/disk rw - ext4 /dev/sdb rw\n")
		self.assertEqual(found["own"], ["/data", "/etc/cron.d/example", "/etc/example", "/opt/example", "/root", "/usr/local/bin/tool",
			"/var/lib/example", "/var/spool/cron/crontabs/anna"])
		self.assertTrue(set(found["own"]) < set(found["paths"]))
		self.assertEqual(found["needs"]["example.service"], ["/etc/example/app.env", "/opt/example", "/opt/example/.venv/bin/uvicorn"])
		self.assertEqual(found["disks"], ["/data/disk"])
		self.assertIn("/data/disk", found["mounts"])

	def test_root_s_folder_is_added_to_and_its_ssh_left_out(self):
		self.facts["10.0.0.19"] = {**self.APP, "paths": [*INVENTORY["paths"], "/opt/example", "/root"]}
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0, system.said)
		copies = [command for command in self.on("10.0.0.19") if command.startswith("rsync ")]
		whole = next(command for command in copies if "/opt/example" in command)
		self.assertIn("--delete", whole)
		self.assertNotIn(" /root ", whole)
		home = next(command for command in copies if " /root " in command)
		self.assertNotIn("--delete", home)
		self.assertIn("--exclude=/root/.ssh", home)

	def test_what_is_not_copied_is_said_and_finish_stops_nothing(self):
		self.facts["10.0.0.19"] = {**self.APP, "needs": {"example.service": ["/mnt/disk/app", "/var/www/app"]}, "disks": ["/mnt/disk"],
			"mounts": ["/mnt/disk"], "running": ["docker.service", "postfix.service", "example.service", "ssh.service", "rsyslog.service"]}
		ssh = self.ssh
		lacks = {"ssh": lambda argv, given: "/mnt/disk/app\n" if "[ -e /mnt/disk/app ]" in argv[-1] else ssh(argv, given)}
		system = self.system(**lacks)
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0, system.said)
		said = "\n".join(system.said)
		self.assertIn("example.service will not start on new, which has no /mnt/disk/app", said)
		self.assertIn("disks of their own: /mnt/disk", said)
		self.assertIn("Harbor does not know: docker. Their settings", said)
		self.remote.clear()
		system = self.system(**lacks)
		self.assertEqual(main(["servers", "move", "new", "finish"], system), 1)
		self.assertIn("example.service needs /mnt/disk/app", system.said[-1])
		self.assertFalse(any("systemctl stop" in command for command in self.on("10.0.0.19")))
		self.assertEqual(self.moves()["new"]["state"], "copied")


class MovesAtOnceTests(unittest.TestCase):
	def test_two_servers_moved_at_once_keep_both_their_states(self):
		"""Two moves change moves.json side by side: neither may write over the other's state"""
		import threading
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		system = RecordingSystem(root=folder.name)
		real = server_move.write_json

		def slow(path, data, *args, **kwargs):
			# The other move reads while this one is between reading and writing
			import time
			time.sleep(0.01)
			return real(path, data, *args, **kwargs)

		def move(target):
			for step in range(15):
				server_move.remember(system, target, state="copying", step=step)

		with mock.patch.object(server_move, "write_json", slow):
			threads = [threading.Thread(target=move, args=(name,)) for name in ("new-a", "new-b")]
			for thread in threads:
				thread.start()
			for thread in threads:
				thread.join()
		found = server_move.moves(system)
		self.assertEqual({"new-a", "new-b"}, set(found))
		self.assertEqual(14, found["new-a"]["step"])
		self.assertEqual(14, found["new-b"]["step"])


class TimeZoneTests(unittest.TestCase):
	def test_the_time_zone_goes_along(self):
		"""kikayo ran on Danish time, its VM came up in UTC: its jobs ran an hour off, and were said to be missed"""
		self.assertIn("/etc/localtime", server_move.FILES)
		self.assertIn("/etc/timezone", server_move.FILES)


MAIL = {**EMPTY, "mailcow": "2026-11a", "fqdn": "mail.example.com"}
MAIL_INVENTORY = {**INVENTORY, "mailcow": True, "has_harbor": False, "packages": {"docker-ce": "5:29"}, "units": {"cron.service": "enabled"},
	"unit_files": [], "data": [], "mounts": [], "admin": "", "running": ["docker.service", "cron.service"],
	"paths": ["/opt/mailcow-dockerized", "/opt/containerd", "/etc/cron.d/nightly"], "size": 2**30}
VOLUME = "/var/lib/docker/volumes/mailcowdockerized_vmail-vol-1/_data"
MAILCOW_FACTS = {"volumes": [{"name": "mailcowdockerized_vmail-vol-1", "path": VOLUME, "driver": "local", "options": {},
	"labels": {"com.docker.compose.project": "mailcowdockerized"}}], "size": 2**30, "outside": [], "others": [],
	"running": ["dovecot-mailcow", "mysql-mailcow"]}


class MailcowMoveTests(MoveCase):
	"""A mail server (mailcow, no Harbor) moved: its volumes go along, and it never runs in two places"""

	def setUp(self):
		super().setUp()
		self.status["10.0.0.19"] = MAIL
		self.facts["10.0.0.19"] = MAIL_INVENTORY
		self.mailcow = MAILCOW_FACTS

	def ssh(self, argv, given):
		host, command = argv[-2].split("@")[1], argv[-1]
		answer = super().ssh(argv, given)
		if command.startswith("python3 - ") and '"folder"' in command:
			return json.dumps(self.mailcow)
		if "ssh-keygen -q" in command:
			return "ssh-ed25519 AAAAmove harbor-move"
		if "SSH_CONNECTION" in command:
			return "10.0.0.5 40000 10.0.0.19 22"
		if "docker" in command and command.startswith("python3 -c"):
			return json.dumps({"error": ""})
		return answer

	def copies(self):
		return [command for command in self.on("10.0.0.19") if command.startswith("rsync ")]

	def start(self):
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0, system.said)
		return system

	def test_its_volumes_are_copied_with_the_owners_numbers(self):
		self.start()
		mailcow = [command for command in self.copies() if VOLUME in command]
		self.assertEqual(len(mailcow), 1)
		self.assertIn("--numeric-ids", mailcow[0])
		self.assertIn("/opt/mailcow-dockerized", mailcow[0])
		others = [command for command in self.copies() if VOLUME not in command]
		self.assertTrue(any("/etc/cron.d/nightly" in command for command in others))
		self.assertFalse(any("/opt/mailcow-dockerized" in command or "--numeric-ids" in command for command in others))
		self.assertTrue(self.moves()["new"]["mailcow"])

	def test_nothing_of_it_is_started_or_stopped_before_finish(self):
		self.start()
		self.assertFalse(any("compose up" in command or "compose create" in command for command in self.on("10.0.0.15")))
		self.assertFalse(any("compose stop" in command for command in self.on("10.0.0.19")))

	def test_it_copies_with_a_key_of_the_moves_own(self):
		self.start()
		self.assertTrue(self.copies())
		self.assertTrue(all("/var/lib/harbor-move/ssh/id_ed25519" in command for command in self.copies()))
		self.assertTrue(any("AAAAmove harbor-move" in command for command in self.on("10.0.0.15")))

	def test_finish_stops_it_before_the_last_copy_and_starts_it_at_the_old_address_only(self):
		self.start()
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "finish"], system), 0, system.said)
		commands = self.on("10.0.0.19")
		stop = next(index for index, command in enumerate(commands) if "compose stop" in command)
		self.assertTrue(any(VOLUME in command for command in commands[:stop]))
		self.assertTrue(any(VOLUME in command for command in commands[stop:]))
		script = next(given for _, command, given in self.remote if command.endswith("mailcow-start.sh"))
		self.assertLess(script.index("10.0.0.19"), script.index("docker compose up"))
		self.assertEqual(self.moves()["new"]["containers"], ["dovecot-mailcow", "mysql-mailcow"])

	def test_cancel_after_finish_starts_it_again_and_keeps_the_new_one_still(self):
		self.start()
		self.assertEqual(main(["servers", "move", "new", "finish"], self.system()), 0)
		self.remote.clear()
		system = self.system()
		self.assertEqual(main(["servers", "move", "new", "cancel"], system), 0, system.said)
		self.assertTrue(any("compose start" in command for command in self.on("10.0.0.19")))
		self.assertTrue(any("disable harbor-mailcow-start.service" in command for command in self.on("10.0.0.15")))
		self.assertTrue(any("disable --now cron.service" in command for command in self.on("10.0.0.15")))
		self.assertEqual(self.moves(), {})

	def test_a_volume_on_a_share_of_its_own_is_refused(self):
		self.mailcow = {**MAILCOW_FACTS, "volumes": [{**MAILCOW_FACTS["volumes"][0], "options": {"type": "nfs"}}]}
		system = self.system()
		self.assertNotEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0)
		self.assertEqual(self.copies(), [])

	def test_a_server_with_neither_harbor_nor_mailcow_is_refused(self):
		self.status["10.0.0.19"] = EMPTY
		system = self.system()
		self.assertNotEqual(main(["servers", "move", "new", "start", "--from", "old"], system), 0)
		self.assertEqual(self.copies(), [])


class FinishAgainTests(MoveCase):
	def test_what_an_earlier_finish_stopped_stays_noted(self):
		self.assertEqual(main(["servers", "move", "new", "start", "--from", "old"], self.system()), 0)
		self.assertEqual(main(["servers", "move", "new", "finish"], self.system()), 0)
		stop = next(command for command in self.on("10.0.0.19") if "harbor-move/stopped" in command)
		self.assertNotIn(": > /var/lib/harbor-move/stopped", stop)


if __name__ == "__main__":
	unittest.main()
