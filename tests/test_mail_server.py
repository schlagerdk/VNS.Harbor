"""A mail server in Servers (harbor/server/mail_server.py, 1.0.149): who may send through its mailcow without a login,
written the same in Postfix's extra.cf and Rspamd's options.inc, and never everyone"""
import json
import unittest

from harbor.server import mail_server

CONF = "MAILCOW_HOSTNAME=mail.example.com\nIPV4_NETWORK=172.22.1\nIPV6_NETWORK=fd4d:6169:6c63:6f77::/64\n"
EXTRA = ("myhostname = mailserver.example.com\n"
         "mynetworks=127.0.0.0/8 [::ffff:127.0.0.0]/104 [::1]/128 [fe80::]/10 172.22.1.0/24 [fd4d:6169:6c63:6f77::]/64 192.168.88.0/24 "
         "172.23.0.0/16 203.0.113.32/28 198.51.100.7/32\n")
OPTIONS = ("local_addrs = [127.0.0.0/8, ::ffff:127.0.0.0/104, ::1/128, fe80::/10, 172.22.1.0/24, fd4d:6169:6c63:6f77::/64, "
           "192.168.88.0/24, 172.23.0.0/16, 203.0.113.32/28, 198.51.100.7/32];\n")


class RelayNetworkTests(unittest.TestCase):
	def test_read_as_the_files_have_them(self):
		base = mail_server.base_networks(CONF)
		self.assertEqual(base[4:], ["172.22.1.0/24", "fd4d:6169:6c63:6f77::/64"])
		self.assertEqual([item for item in mail_server.networks_in_extra(EXTRA) if item not in base],
		                 ["192.168.88.0/24", "172.23.0.0/16", "203.0.113.32/28", "198.51.100.7/32"])
		self.assertEqual(mail_server.networks_in_extra(EXTRA), mail_server.networks_in_options(OPTIONS))

	def test_written_the_same_in_both_and_the_rest_kept(self):
		base = mail_server.base_networks(CONF)
		extra, options = mail_server.with_networks(EXTRA, OPTIONS + "custom = true;\n", ["10.0.0.0/8", "2001:db8::/32"], base)
		self.assertIn("myhostname = mailserver.example.com", extra)
		self.assertIn("custom = true;", options)
		self.assertIn("[2001:db8::]/32", extra, "IPv6 in brackets for Postfix")
		self.assertIn("2001:db8::/32", options)
		self.assertNotIn("192.168.88.0/24", extra, "one taken out is gone")
		self.assertEqual(mail_server.networks_in_extra(extra), mail_server.networks_in_options(options))
		self.assertEqual(mail_server.networks_in_extra(extra)[:6], base, "mailcow's own first, always")
		# A file without the line gets it
		extra, options = mail_server.with_networks("myhostname = x\n", "", ["10.0.0.0/8"], base)
		self.assertTrue(extra.startswith("myhostname = x\nmynetworks=127.0.0.0/8"))
		self.assertTrue(options.startswith("local_addrs = [127.0.0.0/8"))

	def test_never_everyone(self):
		self.assertEqual(mail_server.clean_network("198.51.100.7"), "198.51.100.7/32")
		self.assertEqual(mail_server.clean_network(" 203.0.113.40/28 "), "203.0.113.32/28")
		self.assertEqual(mail_server.clean_network("[2001:db8::]/32"), "2001:db8::/32")
		for wrong in ("0.0.0.0/0", "::/0", "mail.example.com", "", "300.1.1.1"):
			with self.assertRaises(ValueError):
				mail_server.clean_network(wrong)

	def test_the_servers_name_and_its_key(self):
		self.assertTrue(mail_server.HOSTNAME.fullmatch("mail.example.com"))
		self.assertFalse(mail_server.HOSTNAME.fullmatch("example.com"), "mailcow asks before it takes a name without a subdomain")
		self.assertRegex(mail_server.new_key(), r"^[0-9A-F]{6}(-[0-9A-F]{6}){4}$")


class UpdateTests(unittest.TestCase):
	"""mailcow updated from Harbor by its own update.sh (1.0.149): looked for first, run asking nothing, and once more
	when it updated itself and still has an update"""

	def setUp(self):
		import json
		import tempfile
		from pathlib import Path
		from harbor.core.system import RecordingSystem
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail-01": {"host": "10.0.0.100", "user": "root", "port": 22, "mail": True}}))
		self.checks = []

		def ssh(argv):
			command = argv[-1]
			if "update.sh --check" in command:
				return self.checks.pop(0) if self.checks else "3"
			if "mailcow.conf" in command and "git describe" in command:
				return "2026-11b"
			if "docker compose ps" in command:
				return self.stopped
			return ""
		self.stopped = ""
		self.system = RecordingSystem(root=root, answers={"ssh": ssh})

	def test_run_when_there_is_one_and_again_after_it_updated_itself(self):
		self.checks = ["0", "0", "0", "3"]
		mail_server.update(self.system, "mail-01")
		runs = [command for command in self.system.commands if "update.sh -f" in command]
		self.assertEqual(len(runs), 2, "once more: update.sh updated itself and had the update still")
		self.assertIn("--skip-ping-check", runs[0])

	def test_nothing_done_when_up_to_date(self):
		self.checks = ["3"]
		mail_server.update(self.system, "mail-01")
		self.assertFalse(any("update.sh -f" in command for command in self.system.commands))
		self.assertIn("up to date", self.system.said[-1])

	def test_a_container_that_does_not_run_after_it_is_said(self):
		self.checks = ["0", "0", "3"]
		self.stopped = "sogo-mailcow exited"
		from harbor.core.system import Stop
		with self.assertRaises(Stop) as stopped:
			mail_server.update(self.system, "mail-01")
		self.assertIn("sogo-mailcow", str(stopped.exception))


class UseForMailTests(unittest.TestCase):
	"""Use for Mail on a server that runs mailcow, with Mail not set up yet: it failed and asked for the address and
	API key under Mail first. The name comes from mailcow.conf, the key from mailcow over SSH"""

	def setUp(self):
		import json
		import tempfile
		from pathlib import Path
		from unittest.mock import patch
		from harbor.core.system import RecordingSystem
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail-01": {"host": "10.0.0.100", "user": "root", "port": 22}}))
		self.existing = ""
		self.sql = []

		def ssh(argv, input=None):
			command = argv[-1]
			if "git describe" in command:
				return "2026-11b"
			if "mailcow.conf" in command:
				return CONF
			if "SSH_CLIENT" in command:
				return "10.0.0.5"
			if "mysql-mailcow" in command:
				return self.existing
			return ""
		self.system = RecordingSystem(root=root, answers={"ssh": ssh})
		self.saved = {}
		fake = type("Mailcow", (), {"load": staticmethod(lambda: {}), "save": staticmethod(self.saved.update)})
		patcher = patch.object(mail_server, "_mailcow_settings", lambda: fake)
		patcher.start()
		self.addCleanup(patcher.stop)
		addresses = patch.object(mail_server, "harbor_addresses", lambda system, entry: ["10.0.0.5", "203.0.113.41"])
		addresses.start()
		self.addCleanup(addresses.stop)
		real = mail_server._run

		def run(system, entry, command, input=None, check=True):
			if "mysql-mailcow" in command:
				self.sql.append(input)
			return real(system, entry, command, input=input, check=check)
		runner = patch.object(mail_server, "_run", run)
		runner.start()
		self.addCleanup(runner.stop)
		# Made ready for Harbor's servers after: ConnectTests
		self.connected = []
		connect = patch.object(mail_server, "connect", lambda system, name, hostname=None: self.connected.append((name, hostname)))
		connect.start()
		self.addCleanup(connect.stop)

	def test_mailcows_own_key_is_used_and_harbor_may_use_it(self):
		self.existing = "ABCDEF-123456-ABCDEF-123456-ABCDEF\t192.168.88.10\t0\n"
		mail_server.link(self.system, "mail-01")
		self.assertEqual(self.saved["host"], "mail.example.com")
		self.assertEqual(self.saved["key"], "ABCDEF-123456-ABCDEF-123456-ABCDEF")
		self.assertEqual(self.saved["server"], "mail-01")
		self.assertIn("UPDATE api SET allow_from = '192.168.88.10,10.0.0.5,203.0.113.41'", self.sql[-1])
		self.assertFalse(any("INSERT" in item for item in self.sql))
		self.assertEqual(self.connected, [("mail-01", "mail.example.com")])

	def test_a_key_of_harbors_own_when_mailcow_has_none(self):
		mail_server.link(self.system, "mail-01")
		self.assertRegex(self.saved["key"], r"^[0-9A-F]{6}(-[0-9A-F]{6}){4}$")
		self.assertIn("INSERT INTO api", self.sql[-1])
		self.assertIn("'10.0.0.5,203.0.113.41'", self.sql[-1])


class ConnectTests(unittest.TestCase):
	"""A mail server in Harbor made ready for its servers (1.0.199): sql-02's mail went to the mail server's public name,
	came in through the router as the router's address and was refused as a stranger's. Its name at its internal
	address in /etc/hosts, the servers' addresses in its relay, and Harbor's mail through it where none is set up"""

	def setUp(self):
		import json
		import tempfile
		from pathlib import Path
		from unittest.mock import patch
		from harbor.core.system import RecordingSystem
		from harbor.server import master
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({
			"mail-01": {"host": "10.0.0.100", "user": "root", "port": 22, "mail": True},
			"sql-02": {"host": "172.23.3.22", "user": "root", "port": 22, "member": True},
			"web-09": {"host": "192.0.2.9", "user": "root", "port": 22, "member": True}}))
		(root / "var/lib/harbor/hosts-names.json").write_text(json.dumps({"on": True, "names": ["10.0.0.99 mail.example.com mailserver mail"]}))
		self.root = root

		def ssh(argv, input=None):
			command = argv[-1]
			if "SSH_CLIENT" in command:
				return "172.23.3.5"
			if "mailcow.conf" in command:
				return CONF
			if "extra.cf" in command and command.startswith("cat"):
				return EXTRA
			if "options.inc" in command and command.startswith("cat"):
				return OPTIONS
			return ""
		self.system = RecordingSystem(root=root, answers={"ssh": ssh})
		self.system.plan(mail_server.CONNECT_STEPS)
		self.mail = {}
		self.saved_mail = []
		report = type("Report", (), {"load_mail": staticmethod(lambda: dict(self.mail)),
		                             "save_mail": staticmethod(lambda settings: (self.saved_mail.append(settings), self.mail.update(settings)))})
		self.asked = []
		self.relays = []
		self.mailcow = {"host": "mail.example.com", "labels": {}}
		fake = type("Mailcow", (), {"load": staticmethod(lambda: dict(self.mailcow)), "save": staticmethod(self.mailcow.update)})
		for target, name, value in ((mail_server, "_site_report", lambda: report), (mail_server, "_mailcow_settings", lambda: fake),
		                            (mail_server, "_read", lambda system, entry, path: CONF if path.endswith("mailcow.conf") else EXTRA if path.endswith("extra.cf") else OPTIONS),
		                            (mail_server, "set_relay", lambda system, name, networks=None, planned=True: self.relays.append(networks)),
		                            (master, "ask", lambda system, name, entry, method, path, body=None: self.asked.append((name, path, body)) or {"status": 200})):
			patcher = patch.object(target, name, value)
			patcher.start()
			self.addCleanup(patcher.stop)

	def test_its_name_its_relay_and_harbors_mail(self):
		from harbor.server import master
		mail_server.connect(self.system, "mail-01", "mail.example.com")
		# Its name at its internal address, in place of the line it had, written on the members and here. The other names
		# on that line kept with it: they were dropped, and mail (the server's name in Servers) went to DNS, so it was not
		# reached any more
		self.assertEqual(master.hosts_setting(self.system)["names"], ["10.0.0.100 mail.example.com mailserver mail"])
		block = master.hosts_block(self.system)
		self.assertIn("10.0.0.100 mail.example.com mailserver mail\n", block)
		# Set up for its members: its card offers Set up Harbor's mail again only once another is there
		self.assertEqual(json.loads((self.root / "var/lib/harbor/servers.json").read_text())["mail-01"]["mail_set_up"], ["sql-02", "web-09"])
		writes = [index for index, line in enumerate(self.system.commands) if "BEGIN SERVERS" in line]
		self.assertEqual(len(writes), 3, "on both members and on this server")
		# 172.23.0.0/16 holds sql-02 and this server; web-09 is added, by its name
		self.assertEqual(self.relays, [["192.168.88.0/24", "172.23.0.0/16", "203.0.113.32/28", "198.51.100.7/32", "192.0.2.9/32"]])
		self.assertEqual(self.mailcow["labels"], {"192.0.2.9/32": "web-09"})
		# No mail server yet: this one, without a login, and the members told
		self.assertEqual(self.saved_mail, [{"host": "mail.example.com", "port": 587, "security": "starttls", "user": "", "password": "",
		                                    "sender": "harbor@example.com", "to": []}])
		self.assertEqual(sorted(name for name, path, body in self.asked if path == "/api/notifications/inherit"), ["sql-02", "web-09"])

	def test_rspamd_keeps_the_visitors_address_once_it_is_added(self):
		"""Harbor's Rspamd module (X-Visitor-IP, 1.6.35) written as a mail server is added or set up, rspamd restarted
		only where it is not there as Harbor writes it, and one Rspamd does not take only said"""
		from unittest.mock import patch
		from harbor.core.system import Stop
		written = []
		state = {"current": False}

		def write(system, name, on=True, planned=True):
			written.append((name, on, planned))
			if state.get("refused"):
				raise Stop("Rspamd did not take the module")
		with patch.object(mail_server, "visitor_ip", lambda system, name: {"on": state["current"], "current": state["current"]}), \
		     patch.object(mail_server, "set_visitor_ip", write):
			mail_server.connect(self.system, "mail-01", "mail.example.com")
			self.assertEqual(written, [("mail-01", True, False)])
			state["current"] = True
			self.system.plan(mail_server.CONNECT_STEPS)
			mail_server.connect(self.system, "mail-01", "mail.example.com")
			self.assertEqual(len(written), 1, "there already: rspamd not restarted again")
			state.update(current=False, refused=True)
			self.system.plan(mail_server.CONNECT_STEPS)
			mail_server.connect(self.system, "mail-01", "mail.example.com")
			self.assertEqual(len(written), 2)
		self.assertIn("Rspamd did not take the module", self.system.said)

	def test_a_mail_server_set_up_already_is_kept(self):
		self.mail.update(host="smtp.example.org", port=465, security="ssl", user="u", sender="ops@example.org")
		mail_server.connect(self.system, "mail-01", "mail.example.com")
		self.assertEqual(self.saved_mail, [])
		self.assertEqual(self.asked, [])


class OsUpdateTests(unittest.TestCase):
	"""The mail server's OS updates installed from Mail's Status (1.0.203): it said Updates waiting, with nowhere to
	install them. Over SSH, in one shell (sudo runs it all), the security ones by name"""

	def setUp(self):
		import json
		import tempfile
		from pathlib import Path
		from unittest.mock import patch
		from harbor.core.system import RecordingSystem
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail-01": {"host": "10.0.0.100", "user": "admin", "port": 22, "mail": True}}))
		self.system = RecordingSystem(root=root, answers={})
		measured = {"updates": {"count": 2, "reboot": False, "packages": [{"name": "openssl", "security": True}, {"name": "vim", "security": False}]}}
		patcher = patch.object(mail_server, "health", lambda system, name: measured)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_the_security_updates_by_name(self):
		mail_server.os_update(self.system, "mail-01", "security")
		commands = [line for line in self.system.commands if "apt-get" in line or "dpkg" in line]
		self.assertTrue(all("admin@10.0.0.100 sudo -n bash -c" in line for line in commands), commands)
		self.assertIn("install --only-upgrade openssl", commands[-1])
		self.assertNotIn("vim", commands[-1])

	def test_all_of_them(self):
		mail_server.os_update(self.system, "mail-01", "all")
		self.assertIn("upgrade --with-new-pkgs", [line for line in self.system.commands if "apt-get" in line][-1])
		with self.assertRaises(mail_server.Stop):
			mail_server.os_update(self.system, "mail-01", "everything")


class RebootMailServerTests(unittest.TestCase):
	"""Restart… on the mail server was said to be done as soon as SSH answered: mailcow's containers were still starting,
	and Mail, read again at once, got a 502 (1.0.231)"""

	def test_it_is_back_only_once_mailcow_answers(self):
		import json
		import tempfile
		from pathlib import Path
		from unittest.mock import patch
		from harbor.core.system import RecordingSystem
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail-01": {"host": "10.0.0.100", "user": "root", "port": 22, "mail": True}}))
		codes = ["000", "502", "200"]
		asked = []

		def ssh(argv):
			if "http_code" in argv[-1]:
				asked.append(argv[-1])
				return codes.pop(0)
			return ""
		system = RecordingSystem(root=root, answers={"ssh": ssh})
		with patch.object(mail_server.time, "sleep"):
			mail_server.reboot(system, "mail-01")
		self.assertEqual(len(asked), 3, "it waited until mailcow said 200, not only for SSH")
		self.assertIn("HTTPS_PORT", asked[0])
		self.assertIn("mailcow answers", " ".join(system.said))


class RemoveMailServerTests(unittest.TestCase):
	"""Remove server on the mail server asks whether Mail keeps its mailcow: kept, only the server is no longer named
	(Relay and Update need it); forgotten, Mail's address and API key go too"""

	def run_with(self, forget):
		from unittest.mock import patch
		from harbor.server import servers
		state = {"settings": {"host": "mail.example.com", "key": "K", "server": "mail-01"}}
		fake = type("Mailcow", (), {"load": staticmethod(lambda: dict(state["settings"])),
		                            "save": staticmethod(lambda settings: state.update(settings=settings)),
		                            "remove": staticmethod(lambda: state.update(settings=None))})
		with patch.object(mail_server, "_mailcow_settings", lambda: fake):
			servers.forget_mail_server("other", forget)
			self.assertEqual(state["settings"]["server"], "mail-01", "another server's removal touches nothing")
			servers.forget_mail_server("mail-01", forget)
		return state["settings"]

	def test_kept(self):
		self.assertEqual(self.run_with(False), {"host": "mail.example.com", "key": "K"})

	def test_forgotten(self):
		self.assertIsNone(self.run_with(True))


if __name__ == "__main__":
	unittest.main()


class HealthTests(unittest.TestCase):
	"""How the mail server is, for Mail's Status (1.0.155): lib/server_health.py run there as it is, nothing installed"""

	def test_the_helper_measures_and_does_not_run_its_own_main(self):
		import json
		import subprocess
		import sys
		from pathlib import Path
		if not Path("/proc/meminfo").is_file():
			self.skipTest("measures /proc: Linux only")
		helper = Path(__file__).resolve().parents[1] / "lib" / "server_health.py"
		result = subprocess.run([sys.executable, "-c", mail_server.HEALTH_DRIVER], input=helper.read_text(), capture_output=True, text=True, timeout=180)
		found = json.loads(result.stdout.strip().splitlines()[-1])
		self.assertIn("memory", found["now"])
		self.assertIn("/", found["now"]["disks"])
		self.assertGreater(found["uptime"], 0)

	def test_read_from_its_answer_and_said_when_none(self):
		import json
		import tempfile
		from pathlib import Path
		from harbor.core.system import RecordingSystem, Stop
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail-01": {"host": "10.0.0.100", "user": "root", "port": 22, "mail": True}}))
		answer = json.dumps({"now": {"memory": 20.3}, "updates": None, "uptime": 3600})
		system = RecordingSystem(root=root, answers={"ssh": lambda argv: answer})
		self.assertEqual(mail_server.health(system, "mail-01")["uptime"], 3600)
		system = RecordingSystem(root=root, answers={"ssh": lambda argv: ""})
		with self.assertRaises(Stop):
			mail_server.health(system, "mail-01")
