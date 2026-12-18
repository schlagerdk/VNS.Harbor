"""The visitor's address of a website's form mail (1.6.35): the site adds X-Visitor-IP, Rspamd's history keeps no
headers, so Harbor's own module on the mail server keeps it as a symbol's option that weighs nothing, Mail's Rspamd
list shows it, and a module Rspamd does not take is put back before rspamd is restarted"""
import json
import unittest
from unittest.mock import patch

from harbor.core.system import RecordingSystem, Result, Stop
from harbor.server import mail_server
from lib import mailcow


class FakeMailServer:
	"""The mail server's files, its rspamd and what Rspamd's own check says, as the commands Harbor sends find them"""

	def __init__(self):
		self.files = {f"{mail_server.MAILCOW}/mailcow.conf": "MAILCOW_HOSTNAME=mail.example.com\n", mail_server.VISITOR_IP_CONF: "# rspamd.conf.local\n"}
		self.check = "syntax OK"
		self.restarts = 0
		self.commands = []
		self.redis = []
		self.redis_answer = ""
		self.touched = 0

	def run(self, system, entry, command, input=None, check=True):
		self.commands.append(command)
		if "rspamadm configtest" in command:
			return Result(0 if self.check == "syntax OK" else 1, self.check + "\n", "")
		if "restart rspamd-mailcow" in command:
			self.restarts += 1
			return Result(0, "", "")
		if mail_server.READ_MARK in command:
			paths = [part.split("cat ", 1)[1].split(" 2>/dev/null")[0] for part in command.split("; echo")[:-1] if "cat " in part]
			return Result(0, "".join(self.files.get(path, "") + mail_server.READ_MARK + "\n" for path in paths), "")
		if "redis-cli" in command:
			self.redis.append(command)
			return Result(0, self.redis_answer, "")
		if command.startswith("touch "):
			self.touched += 1
			return Result(0, "", "")
		if command.startswith(f"test -f {mail_server.VISITOR_RULES_MAP} ||"):
			self.files.setdefault(mail_server.VISITOR_RULES_MAP, mail_server.rules_text([]))
			return Result(0, "", "")
		if command.startswith(f"test -f {mail_server.VISITOR_BLOCKED_MAP} ||"):
			self.files.setdefault(mail_server.VISITOR_BLOCKED_MAP, mail_server.VISITOR_BLOCKED_HEAD)
			return Result(0, "", "")
		path = next((each for each in (mail_server.VISITOR_IP_FILE, mail_server.VISITOR_IP_CONF) if f"test -f {each}" in command or command == f"rm -f {each}"), None)
		backup = f"{path}.harbor-bak"
		if command.startswith("if test -f") and "cp -p" in command:
			self.files.pop(backup, None)
			if path in self.files:
				self.files[backup] = self.files[path]
		elif command.startswith("if test -f") and "mv " in command:
			if backup in self.files:
				self.files[path] = self.files.pop(backup)
			else:
				self.files.pop(path, None)
		elif command.startswith("rm -f"):
			self.files.pop(path, None)
		return Result(0, "", "")

	def read(self, system, entry, path):
		return self.files.get(path, "")

	def write(self, system, entry, path, text):
		self.files[path] = text


class ModuleTests(unittest.TestCase):
	def setUp(self):
		self.server = FakeMailServer()
		for name, value in (("_entry", lambda system, name: {"host": "mail.example.com"}), ("_run", self.server.run),
		                    ("_read", self.server.read), ("_write", self.server.write), ("VISITOR_SETTLE", 0)):
			patcher = patch.object(mail_server, name, value)
			patcher.start()
			self.addCleanup(patcher.stop)
		self.system = RecordingSystem(root="/nonexistent")

	def test_written_checked_and_rspamd_restarted(self):
		self.assertEqual({key: value for key, value in mail_server.visitor_ip(self.system, "mail-01").items() if key in ("on", "current")}, {"on": False, "current": False})
		mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertEqual({key: value for key, value in mail_server.visitor_ip(self.system, "mail-01").items() if key in ("on", "current")}, {"on": True, "current": True})
		self.assertEqual(self.server.restarts, 1)
		lua = self.server.files[mail_server.VISITOR_IP_FILE]
		self.assertIn('name = "VNS_VISITOR_IP"', lua)
		self.assertIn("score = 0.0", lua, "shown only: it never weighs on a message")
		self.assertIn('task:get_header("X-Visitor-IP")', lua)
		self.assertIn("ip:is_valid()", lua, "only an address is kept")
		self.assertEqual(lua.count("{"), lua.count("}"))
		# Rspamd turns off a module without a section of its own: it is in rspamd.conf.local, its comment kept
		conf = self.server.files[mail_server.VISITOR_IP_CONF]
		self.assertTrue(conf.startswith("# rspamd.conf.local\n"))
		self.assertIn("vns_visitor_ip {\n  enabled = true;\n}", conf)
		mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertEqual(self.server.files[mail_server.VISITOR_IP_CONF], conf, "written once, however often")

	def test_one_rspamd_does_not_take_is_put_back_and_rspamd_not_restarted(self):
		self.server.files[mail_server.VISITOR_IP_FILE] = "-- the old one\n"
		self.server.check = "cannot load lua file /etc/rspamd/plugins.d/vns_visitor_ip.lua"
		with self.assertRaises(Stop) as stopped:
			mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertIn("cannot load lua file", str(stopped.exception))
		self.assertEqual(self.server.files[mail_server.VISITOR_IP_FILE], "-- the old one\n")
		self.assertEqual(self.server.files[mail_server.VISITOR_IP_CONF], "# rspamd.conf.local\n")
		self.assertEqual(self.server.restarts, 0)
		# None before: none after
		del self.server.files[mail_server.VISITOR_IP_FILE]
		with self.assertRaises(Stop):
			mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertNotIn(mail_server.VISITOR_IP_FILE, self.server.files)

	def test_taken_away(self):
		mail_server.set_visitor_ip(self.system, "mail-01")
		mail_server.set_visitor_ip(self.system, "mail-01", on=False)
		self.assertEqual({key: value for key, value in mail_server.visitor_ip(self.system, "mail-01").items() if key in ("on", "current")}, {"on": False, "current": False})
		self.assertEqual(self.server.files[mail_server.VISITOR_IP_CONF], "# rspamd.conf.local\n")
		self.assertEqual(self.server.restarts, 2)

	def test_a_blocked_visitors_mail_is_refused(self):
		"""Block on a message's visitor (1.6.35): the address in Harbor's map, which the module reads, and its mail
		weighs more than reject's score. Nothing restarted where the module is there already"""
		lua = mail_server.VISITOR_IP_LUA
		self.assertIn(f'url = "{mail_server.VISITOR_BLOCKED_IN_RSPAMD}"', lua)
		self.assertIn('name = "VNS_VISITOR_BLOCKED"', lua)
		self.assertGreater(float(mail_server.VISITOR_BLOCKED_SCORE), 15, "more than mailcow's reject score")
		mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertEqual(self.server.files[mail_server.VISITOR_BLOCKED_MAP], mail_server.VISITOR_BLOCKED_HEAD, "made with the module")
		blocked = mail_server.block_visitor(self.system, "mail-01", " 192.0.2.44 ")
		mail_server.block_visitor(self.system, "mail-01", "192.0.2.44")
		mail_server.block_visitor(self.system, "mail-01", "2001:DB8::1")
		self.assertEqual(blocked[0]["ip"], "192.0.2.44")
		self.assertRegex(blocked[0]["since"], r"^\d{4}-\d{2}-\d{2}$")
		text = self.server.files[mail_server.VISITOR_BLOCKED_MAP]
		self.assertEqual(text.count("192.0.2.44"), 1, "blocked once")
		self.assertEqual([item["ip"] for item in mail_server.visitor_ip(self.system, "mail-01")["blocked"]], ["192.0.2.44", "2001:db8::/64"])
		self.assertEqual(self.server.restarts, 1)
		mail_server.block_visitor(self.system, "mail-01", "192.0.2.44", block=False)
		self.assertEqual([item["ip"] for item in mail_server.visitor_ip(self.system, "mail-01")["blocked"]], ["2001:db8::/64"])
		# An IPv6 visitor is its /64: its own addresses change by themselves within the line
		self.assertEqual(mail_server.clean_visitor("2a01:799:1098:be00:1a2b:3c4d:5e6f:7788"), "2a01:799:1098:be00::/64")
		self.assertEqual(mail_server.clean_visitor("2a01:799:1098:be00::/64"), "2a01:799:1098:be00::/64")
		with self.assertRaises(ValueError):
			mail_server.clean_visitor("2a01:799::/48")
		for wrong in ("", "mail.example.com", "192.0.2.0/24", "127.0.0.1", "0.0.0.0"):
			with self.assertRaises(ValueError):
				mail_server.block_visitor(self.system, "mail-01", wrong)

	def test_block_where_the_module_is_not_writes_the_list_first(self):
		"""A list written just as rspamd started again was not read until it changed once more: the list is written, then
		the module"""
		mail_server.block_visitor(self.system, "mail-01", "192.0.2.44")
		self.assertTrue(mail_server.visitor_ip(self.system, "mail-01")["current"])
		self.assertIn("192.0.2.44", self.server.files[mail_server.VISITOR_BLOCKED_MAP])
		restart = next(index for index, command in enumerate(self.server.commands) if "restart rspamd-mailcow" in command)
		self.assertFalse(any("vns_visitor_blocked" in command and not command.startswith("touch ") and mail_server.READ_MARK not in command for command in self.server.commands[restart:]))

	def test_the_list_read_as_written(self):
		text = mail_server.blocked_text([{"ip": "192.0.2.44", "since": "2026-12-18"}, {"ip": "198.51.100.7", "since": ""}])
		self.assertTrue(text.startswith("# Written by VNS Harbor"))
		self.assertIn("192.0.2.44 2026-12-18\n198.51.100.7\n", text)
		self.assertEqual(mail_server.blocked_in(text + "not an address\n# 203.0.113.9\n192.0.2.44 again\n"),
		                 [{"ip": "192.0.2.44", "since": "2026-12-18"}, {"ip": "198.51.100.7", "since": ""}])

	def test_lists_made_new_to_rspamd_once_it_runs_again(self):
		"""A list written as rspamd started again was not read until it changed once more (seen on the mail server)"""
		mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertEqual(self.server.touched, 1)
		self.assertEqual(mail_server.rules_in(self.server.files[mail_server.VISITOR_RULES_MAP]), [], "the rules made with the module")

	def test_rules_written_as_harbor_writes_them(self):
		"""Rules for form mail (1.6.35): the same visitor, or the same message to the same recipients, so many times
		within so many minutes; watching only, or blocking for so many hours"""
		saved = mail_server.set_visitor_rules(self.system, "mail-01", [{"kind": "visitor", "count": "3", "minutes": 10, "action": "watch"},
		                                                              {"id": "spam-1", "kind": "message", "count": 3, "minutes": 5, "action": "block", "hours": 2, "on": False}])
		self.assertRegex(saved[0]["id"], r"^[0-9a-f]{8}$", "a new rule gets an id of its own")
		self.assertEqual(saved[0], {**saved[0], "count": 3, "hours": 24, "on": True})
		self.assertEqual(saved[1], {"id": "spam-1", "kind": "message", "count": 3, "minutes": 5, "action": "block", "hours": 2, "on": False})
		self.assertEqual(mail_server.visitor_ip(self.system, "mail-01")["rules"], saved)
		self.assertTrue(mail_server.visitor_ip(self.system, "mail-01")["current"], "the module written where it was not")
		for wrong in ({"kind": "anything", "count": 3, "minutes": 1, "action": "watch"}, {"kind": "visitor", "count": 1, "minutes": 1, "action": "watch"},
		              {"kind": "visitor", "count": 3, "minutes": 0, "action": "watch"}, {"kind": "visitor", "count": 3, "minutes": 1, "action": "reject"},
		              {"kind": "visitor", "count": "x", "minutes": 1, "action": "watch"}, "rule"):
			with self.assertRaises(ValueError):
				mail_server.set_visitor_rules(self.system, "mail-01", [wrong])
		with self.assertRaises(ValueError):
			mail_server.set_visitor_rules(self.system, "mail-01", [{"id": "a", "kind": "visitor", "count": 3, "minutes": 1, "action": "watch"}] * 2)

	def test_the_same_message_is_the_same_to_the_same_recipients(self):
		"""The same text to someone else is not the same message: the fingerprint has the sender, every recipient
		(sorted), the subject and the text"""
		lua = mail_server.VISITOR_IP_LUA
		fingerprint = lua[lua.index("local function fingerprint(task)"):lua.index("local id = rspamd_config:register_symbol")]
		for part in ('task:get_from("mime")', 'task:get_recipients("any")', "table.sort(to)", "task:get_subject()", "task:get_digest()"):
			self.assertIn(part, fingerprint)
		self.assertIn("kind == 'message' and fingerprint or ip", lua)
		self.assertIn('ip:apply_mask(64):to_string() .. "/64"', lua, "an IPv6 visitor counted by its /64")
		self.assertNotIn("@@", lua)

	def test_who_a_rule_blocked_from_redis_and_let_in_at_once(self):
		self.server.files[mail_server.VISITOR_IP_FILE] = mail_server.VISITOR_IP_LUA
		self.server.redis_answer = "vns:blocked:192.0.2.61 3586 6b95c981\nvns:blocked:not-an-ip 10 x\nvns:blocked:2001:db8::/64 -2 a1\n"
		self.assertEqual(mail_server.visitor_ip(self.system, "mail-01")["auto"],
		                 [{"ip": "192.0.2.61", "rule": "6b95c981", "seconds": 3586}, {"ip": "2001:db8::/64", "rule": "a1", "seconds": 0}])
		self.server.redis = []
		mail_server.block_visitor(self.system, "mail-01", "192.0.2.61", block=False)
		self.assertTrue(any("DEL vns:blocked:192.0.2.61" in command for command in self.server.redis))

	def test_a_newer_module_is_never_written_over(self):
		"""harbor.vns.dk on 1.6.35 said Module out of date of the newer one linux-01 had installed, and Install would have
		put the older back (1.6.36): a newer one is current, and is not written over"""
		newer = mail_server.VISITOR_IP_LUA.replace(f"module version {mail_server.VISITOR_IP_VERSION}", f"module version {mail_server.VISITOR_IP_VERSION + 1}")
		self.server.files[mail_server.VISITOR_IP_FILE] = newer
		self.server.files[mail_server.VISITOR_IP_CONF] = mail_server.with_visitor_section("")
		state = mail_server.visitor_ip(self.system, "mail-01")
		self.assertTrue(state["current"] and state["newer"])
		self.assertEqual(state["version"], mail_server.VISITOR_IP_VERSION + 1)
		with self.assertRaises(Stop):
			mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertEqual(self.server.files[mail_server.VISITOR_IP_FILE], newer)
		self.assertEqual(self.server.restarts, 0)
		# An older one (no version: from before versions) is out of date
		self.server.files[mail_server.VISITOR_IP_FILE] = "-- an older module\n"
		self.assertFalse(mail_server.visitor_ip(self.system, "mail-01")["current"])

	def test_a_server_without_mailcow_is_left_alone(self):
		del self.server.files[f"{mail_server.MAILCOW}/mailcow.conf"]
		with self.assertRaises(Stop):
			mail_server.set_visitor_ip(self.system, "mail-01")
		self.assertEqual(self.server.commands, [])


class HistoryTests(unittest.TestCase):
	def history(self, symbols):
		answers = {"rspamd-stats": {}, "rspamd-history/1000": [{"unix_time": 1, "action": "no action", "symbols": symbols}]}

		def call(request, timeout=None):
			body = next(value for key, value in answers.items() if request.full_url.endswith(key))
			return type("Answer", (), {"read": lambda self: json.dumps(body).encode(), "__enter__": lambda self: self, "__exit__": lambda self, *a: None,
			                           "status": 200, "headers": {}})()
		return mailcow.rspamd({"host": "mail.example.com", "key": "x"}, opener=call)["history"][0]

	def test_the_visitors_address_from_the_symbol(self):
		message = self.history({"VNS_VISITOR_IP": {"score": 0, "options": ["192.0.2.44"]}, "MIME_GOOD": {"score": -0.1}})
		self.assertEqual(message["visitor_ip"], "192.0.2.44")
		self.assertEqual([symbol["name"] for symbol in message["symbols"]], ["MIME_GOOD"], "it weighs nothing, so it is no symbol shown")
		self.assertEqual(self.history({"VNS_VISITOR_IP": {"score": 0, "options": ["2001:DB8::1"]}})["visitor_ip"], "2001:db8::1")
		self.assertEqual(self.history({"VNS_VISITOR_IP": {"score": 0, "options": ["2001:DB8::1"]}})["visitor_key"], "2001:db8::/64")
		self.assertEqual(message["visitor_key"], "192.0.2.44")
		self.assertFalse(message["visitor_blocked"])
		refused = self.history({"VNS_VISITOR_IP": {"score": 0, "options": ["192.0.2.44"]}, "VNS_VISITOR_BLOCKED": {"score": 50, "options": ["192.0.2.44"]}})
		self.assertTrue(refused["visitor_blocked"])
		ruled = self.history({"VNS_RULE_WATCH": {"score": 0, "options": ["a1"]}, "VNS_RULE_BLOCKED": {"score": 50, "options": ["spam-1", "<x>"]}})
		self.assertEqual(ruled["rules"], [{"id": "spam-1", "action": "block"}, {"id": "a1", "action": "watch"}])
		self.assertTrue(ruled["visitor_blocked"])

	def test_what_a_rule_counted_is_kept(self):
		counted = self.history({"VNS_RULE_COUNT": {"score": 0, "options": ["a1:2/3", "spam-1:5/3:0a1b2c3d", "<x>:1/2", "b2:1/2:XYZ"]}, "VNS_RULE_WATCH": {"score": 0, "options": ["spam-1"]}})
		self.assertEqual(counted["rule_counts"], [{"id": "a1", "n": 2, "count": 3, "series": ""}, {"id": "spam-1", "n": 5, "count": 3, "series": "0a1b2c3d"}])
		self.assertEqual(counted["rules"], [{"id": "spam-1", "action": "watch"}])
		# Refused later as the rule had blocked the visitor: that rule's block
		later = self.history({"VNS_VISITOR_BLOCKED": {"score": 50, "options": ["192.0.2.44", "rule spam-1"]}})
		self.assertEqual(later["rules"], [{"id": "spam-1", "action": "block"}])
		self.assertEqual(self.history({})["rule_counts"], [])

	def test_a_newsletter_is_told(self):
		self.assertTrue(self.history({"VNS_NEWSLETTER": {"score": 0}, "VNS_VISITOR_IP": {"score": 0, "options": ["192.0.2.44"]}})["newsletter"])
		self.assertFalse(self.history({})["newsletter"])
		self.assertIn('task:get_header("List-Unsubscribe")', mail_server.VISITOR_IP_LUA)

	def test_the_module_counts_and_says_so(self):
		self.assertIn("VNS_RULE_COUNT", mail_server.VISITOR_IP_LUA)
		self.assertIn("VNS Harbor module version 6", mail_server.VISITOR_IP_LUA)
		self.assertNotIn("@@", mail_server.VISITOR_IP_LUA)

	def test_none_or_no_address_is_none(self):
		for symbols in ({}, {"VNS_VISITOR_IP": {"score": 0}}, {"VNS_VISITOR_IP": {"options": ["<script>"]}}):
			self.assertEqual(self.history(symbols)["visitor_ip"], "")


if __name__ == "__main__":
	unittest.main()
