"""A mail server in Servers (harbor/server/mail_server.py, 1.0.149): who may send through its mailcow without a login,
written the same in Postfix's extra.cf and Rspamd's options.inc, and never everyone"""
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


if __name__ == "__main__":
	unittest.main()
