"""The loop rule of a relay domain on the mail server (harbor servers mail-loop, 1.0.222): split delivery between Google
and mailcow sent an address that exists nowhere back and forth. A Postfix header check refuses it; Harbor reads it
back, writes a domain's rule from one template, keeps both files first, restarts postfix and puts them back when
postfix does not run with them"""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harbor.core.system import RecordingSystem, Result, Stop
from harbor.server import mail_server

EXTRA = "myhostname = mailserver.example.com\nmynetworks=127.0.0.0/8 192.168.88.0/24\n"
RULE = r"/^Received: from mailserver\.example\.com .*by mx\.google\.com .*for <[^>]+@shop\.dk>/  REJECT 5.1.1 Recipient address does not exist"


class FakeServer:
	"""The mail server's files and its postfix, as the commands Harbor sends over SSH find them"""

	def __init__(self, files):
		self.files = dict(files)
		self.restarts = 0
		self.fatal = ""
		self.postmap = ""
		self.running = True

	def uses(self):
		value = mail_server._setting(self.files.get(mail_server.EXTRA, ""), "header_checks") or ""
		return value

	def __call__(self, argv, input=None):
		command = argv[-1]
		if command.startswith("cat ") and "2>/dev/null" in command:
			return self.files.get(command.split()[1].strip("'"), "").rstrip("\n") if self.files.get(command.split()[1].strip("'")) else ""
		if command.startswith("mkdir -p"):
			path = re.search(r"cat > (\S+)\.harbor-new", command)[1].strip("'")
			self.files[path] = input
			return ""
		if command.startswith("test -f") and "&& echo yes" in command:
			return "yes" if command.split()[2] in self.files else Result(1, "", "")
		if command.startswith("test -f") and "cp -p" in command:
			source, target = re.search(r"cp -p (\S+) (\S+)", command).groups()
			if command.split()[2] in self.files:
				self.files[target] = self.files[source]
			return ""
		if command.startswith("rm -f"):
			self.files.pop(command.split()[-1], None)
			return ""
		if "restart postfix-mailcow" in command:
			self.restarts += 1
			return ""
		if "docker compose ps" in command:
			state = "running|Up 5 seconds" if self.running else "exited|Exited (1)"
			return f"{state}\n@@harbor@@\n{self.uses()}\n@@harbor@@\nmailserver.example.com"
		if "postmap" in command:
			return self.postmap
		if "docker compose logs" in command:
			return self.fatal
		if "mailcow.conf" in command:
			return "MAILCOW_HOSTNAME=mail.example.com"
		return ""


class LoopRuleTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		(root / "var/lib/harbor").mkdir(parents=True)
		(root / "var/lib/harbor/servers.json").write_text(json.dumps({"mail-01": {"host": "10.0.0.100", "user": "root", "port": 22, "mail": True}}))
		self.root = root
		self.server = FakeServer({f"{mail_server.MAILCOW}/mailcow.conf": "MAILCOW_HOSTNAME=mail.example.com\n", mail_server.EXTRA: EXTRA})
		self.system = RecordingSystem(root=root, answers={"ssh": self.server})
		self.relay = "nonlocal"
		relay = patch.object(mail_server, "_relay_of", lambda domain: self.relay)
		relay.start()
		self.addCleanup(relay.stop)

	def test_the_template(self):
		self.assertEqual(mail_server.loop_rule("shop.dk", "mailserver.example.com"), RULE)
		self.assertEqual([item["domain"] for item in mail_server.loop_rules(RULE + "\n# mine\n/^Subject: x/ REJECT\n")], ["shop.dk", "", ""])
		self.assertEqual(mail_server.loop_rules(RULE.replace("  REJECT", " REJECT"))[0]["domain"], "shop.dk", "the spaces before its action as typed")
		self.assertEqual(mail_server.loop_rules(RULE.replace("[^>]+", ".*"))[0]["domain"], "", "a rule of one's own is not Harbor's")
		for wrong in ("shop.dk/ REJECT", "", "a b.dk"):
			with self.assertRaises(Stop):
				mail_server.loop_rule(wrong, "mailserver.example.com")

	def test_another_mail_server(self):
		"""Split delivery with another mail server than Google: its name in the rule, and *. for every name under it"""
		rule = mail_server.loop_rule("shop.dk", "mailserver.example.com", "*.mx.example.net")
		self.assertIn(r".*by [^ ]*\.mx\.example\.net .*for", rule)
		self.assertEqual([(item["domain"], item["by"]) for item in mail_server.loop_rules(rule)], [("shop.dk", "*.mx.example.net")])
		self.assertTrue(re.search(rule.split("/")[1], "Received: from mailserver.example.com (x [192.0.2.1]) by in-1.mx.example.net with ESMTPS for <nobody@shop.dk>; Mon"))
		self.assertFalse(re.search(rule.split("/")[1], "Received: from mailserver.example.com by mx.google.com with ESMTPS for <nobody@shop.dk>"))
		for wrong in ("", "*.", "a b", "mx.example.net/ REJECT"):
			with self.assertRaises(Stop, msg=wrong):
				mail_server.loop_by(wrong)
		# One for Google does not count as written for another server: Add writes the domain's rule anew in its place
		self.server.files[mail_server.LOOP_FILE] = RULE + "\n"
		mail_server.set_loop(self.system, "mail-01", "shop.dk", by="*.mx.example.net")
		self.assertEqual(self.server.files[mail_server.LOOP_FILE], mail_server.loop_rule("shop.dk", "mailserver.example.com", "*.mx.example.net") + "\n")

	def test_the_domains_own_code_and_words(self):
		"""What the sender is told is the domain's own, given with its rule (1.0.222): read back from the line"""
		mail_server.set_loop(self.system, "mail-01", "shop.dk", code="5.7.1", text="No such user here")
		line = self.server.files[mail_server.LOOP_FILE].strip()
		self.assertTrue(line.endswith("/  REJECT 5.7.1 No such user here"))
		self.assertEqual([(item["domain"], item["code"], item["text"]) for item in mail_server.loop_rules(line)], [("shop.dk", "5.7.1", "No such user here")])
		# Another code for the same domain: its line written anew in place of the old one
		mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.assertEqual(self.server.files[mail_server.LOOP_FILE], RULE + "\n")
		for code, text in (("4.1.1", "x"), ("5.1", "x"), ("5.1.1", ""), ("5.1.1", "a/ b"), ("5.1.1", "x\nheader_checks = y")):
			with self.assertRaises(Stop, msg=(code, text)):
				mail_server.loop_said(code, text)

	def test_split_delivery_off_and_on_again(self):
		"""Off is off on the server (1.0.222: it only hid the loop protection, extra.cf still named the rules): header_checks
		taken out and postfix restarted, the rules kept for On, which names them again"""
		saved = {}
		fake = type("Mailcow", (), {"load": staticmethod(lambda: {"host": "mail.example.com", **saved}), "save": staticmethod(lambda settings: (saved.clear(), saved.update(settings)))})
		with patch.object(mail_server, "_mailcow_settings", lambda: fake):
			mail_server.set_loop(self.system, "mail-01", "shop.dk")
			restarts = self.server.restarts
			mail_server.set_split(self.system, "mail-01", False)
			self.assertEqual(self.server.files[mail_server.EXTRA], EXTRA, "extra.cf as it was before the rule")
			self.assertEqual(self.server.files[mail_server.LOOP_FILE], RULE + "\n", "the rules kept")
			self.assertEqual(self.server.restarts, restarts + 1)
			self.assertNotIn("split_delivery", saved)
			mail_server.set_split(self.system, "mail-01", True)
			self.assertIn(f"header_checks = {mail_server.LOOP_TABLE}", self.server.files[mail_server.EXTRA])
			self.assertTrue(saved["split_delivery"])
			self.assertEqual(self.server.restarts, restarts + 2)
			# On again with nothing to change: postfix left alone
			mail_server.set_split(self.system, "mail-01", True)
			self.assertEqual(self.server.restarts, restarts + 2)
			# On is kept on the server too, so another Harbor reads it there (1.0.223: a member that added the server
			# again showed Off where the master had it on)
			self.assertTrue(mail_server.split_marked(self.server.files[mail_server.EXTRA]))
			self.assertIn(mail_server.SPLIT_MARK, self.server.files[mail_server.EXTRA])
			mail_server.set_split(self.system, "mail-01", False)
			self.assertNotIn(mail_server.SPLIT_MARK, self.server.files[mail_server.EXTRA])
			self.assertFalse(mail_server.split_marked(self.server.files[mail_server.EXTRA]))

	def test_on_without_rules_only_marks_it(self):
		"""On before any rule (1.0.223): the mark alone in extra.cf, Postfix not held to read a table it is not given"""
		saved = {}
		fake = type("Mailcow", (), {"load": staticmethod(lambda: {"host": "mail.example.com", **saved}), "save": staticmethod(lambda settings: (saved.clear(), saved.update(settings)))})
		with patch.object(mail_server, "_mailcow_settings", lambda: fake):
			mail_server.set_split(self.system, "mail-01", True)
		extra = self.server.files[mail_server.EXTRA]
		self.assertIn(mail_server.SPLIT_MARK, extra)
		self.assertNotIn("header_checks", extra)
		self.assertTrue(mail_server.split_marked(extra))
		self.assertTrue(saved["split_delivery"])

	def test_off_keeps_the_other_tables(self):
		extra = EXTRA + f"header_checks = pcre:/x.pcre, {mail_server.LOOP_TABLE}\nnested_header_checks =\n"
		self.assertEqual(mail_server.without_header_checks(extra), EXTRA + "header_checks = pcre:/x.pcre\nnested_header_checks =\n")
		self.assertEqual(mail_server.without_header_checks(EXTRA), EXTRA, "nothing to take out")

	def test_header_checks_as_postfix_reads_them(self):
		self.assertEqual(mail_server.header_checks(EXTRA)["state"], "missing")
		self.assertEqual(mail_server.header_checks(EXTRA + f"header_checks = {mail_server.LOOP_TABLE}\n")["state"], "on")
		self.assertEqual(mail_server.header_checks(EXTRA + "header_checks = pcre:/x.pcre,\n  pcre:/opt/postfix/conf/custom_loop.pcre\n")["state"], "on")
		self.assertEqual(mail_server.header_checks(EXTRA + "header_checks = pcre:/x.pcre\n")["state"], "other")
		self.assertEqual(mail_server.header_checks(EXTRA + f"header_checks = {mail_server.LOOP_TABLE}\nheader_checks = pcre:/x.pcre\n")["state"], "other", "the last line wins")
		written = mail_server.with_header_checks(EXTRA)
		self.assertTrue(written.startswith(EXTRA), "the rest as it was")
		self.assertIn(f"header_checks = {mail_server.LOOP_TABLE}\nnested_header_checks =\n", written)

	def test_relay_may_have_it_too(self):
		self.relay = "relay"
		mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.assertEqual(self.server.files[mail_server.LOOP_FILE], RULE + "\n")

	def test_added_read_back_and_kept(self):
		mail_server.set_loop(self.system, "mail-01", "shop.dk")
		files = self.server.files
		self.assertEqual(files[mail_server.LOOP_FILE], RULE + "\n")
		self.assertIn(f"header_checks = {mail_server.LOOP_TABLE}", files[mail_server.EXTRA])
		self.assertTrue(any(path.startswith(mail_server.EXTRA + ".harbor-bak.") for path in files), "extra.cf kept first")
		self.assertEqual(self.server.restarts, 1)
		read = mail_server.loop(self.system, "mail-01")
		self.assertEqual(read["header_checks"]["state"], "on")
		self.assertTrue(read["postfix"]["uses"])
		self.assertEqual([item["domain"] for item in read["rules"]], ["shop.dk"])
		self.assertTrue(read["changes"]["shop.dk"]["ok"])
		self.assertEqual(read["defaults"], {"by": "mx.google.com", "code": "5.1.1", "text": "Recipient address does not exist"})
		self.assertEqual(read["rules"][0]["code"], "5.1.1")
		# Again: nothing to change, postfix left alone
		mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.assertEqual(self.server.restarts, 1)

	def test_edited_in_its_place(self):
		"""Edit… (1.0.222): a rule set to the wrong server, code or words is written again in its place, the file's other
		lines left, and the change said as one"""
		self.server.files[mail_server.LOOP_FILE] = "# mine\n" + mail_server.loop_rule("shop.dk", "mailserver.example.com", "mx.wrong.example") + "\n"
		mail_server.set_loop(self.system, "mail-01", "shop.dk", code="5.7.1", text="Delivery not authorized")
		self.assertEqual(self.server.files[mail_server.LOOP_FILE],
		                 "# mine\n" + mail_server.loop_rule("shop.dk", "mailserver.example.com", code="5.7.1", text="Delivery not authorized") + "\n")
		change = mail_server.loop(self.system, "mail-01")["changes"]["shop.dk"]
		self.assertTrue(change["said"].startswith("Changed the loop rule of shop.dk"))
		self.assertEqual(self.server.restarts, 1)

	def test_edit_starts_from_the_rules_own(self):
		"""Edit…'s dialog (1.0.222): the Add loop rule dialog filled in from the rule, saved as an add, which writes it again"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		self.assertIn('tonedButton("Edit…", "pencil", "gray", () => changeMailLoop(box, found, "edit", item))', source)
		change = source[source.index("async function changeMailLoop("):]
		change = change[:change.index("\n}\n")]
		self.assertIn("const start = rule ? { by: rule.by, code: rule.code, text: rule.text } : defaults;", change)
		self.assertIn('mode: "add", by: by.value', change)

	def test_removed_with_the_other_lines_left(self):
		self.server.files[mail_server.LOOP_FILE] = "# mine\n" + RULE + "\n/^Subject: x/ REJECT\n"
		self.server.files[mail_server.EXTRA] = EXTRA + f"header_checks = {mail_server.LOOP_TABLE}\n"
		mail_server.set_loop(self.system, "mail-01", "shop.dk", add=False)
		self.assertEqual(self.server.files[mail_server.LOOP_FILE], "# mine\n/^Subject: x/ REJECT\n")
		self.assertIn("header_checks", self.server.files[mail_server.EXTRA], "the line stays")
		self.assertEqual(self.server.restarts, 1)

	def test_put_back_when_postfix_does_not_take_it(self):
		self.server.fatal = "postfix/master: fatal: bad table"
		with self.assertRaises(Stop) as stopped:
			mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.assertIn("back as they were", str(stopped.exception))
		self.assertEqual(self.server.files[mail_server.EXTRA], EXTRA)
		self.assertNotIn(mail_server.LOOP_FILE, self.server.files, "a file that was not there is not left")
		self.assertEqual(self.server.restarts, 2, "restarted again with the old files")
		self.assertFalse(mail_server.loop(self.system, "mail-01")["changes"]["shop.dk"]["ok"])

	def test_a_rule_postfix_cannot_read_is_never_restarted_with(self):
		self.server.postmap = "postmap: warning: pcre map /opt/postfix/conf/custom_loop.pcre, line 1: ignoring unrecognized request"
		with self.assertRaises(Stop):
			mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.assertEqual(self.server.restarts, 1, "only to put the old back")

	def test_only_a_relay_domain_and_never_over_other_tables(self):
		# Only a domain this server sends back to Google in part: not one with its mailboxes here, nor Relay All (1.0.222)
		for relay in ("", "all"):
			self.relay = relay
			with self.assertRaises(Stop, msg=relay):
				mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.relay = "nonlocal"
		self.server.files[mail_server.EXTRA] = EXTRA + "header_checks = pcre:/x.pcre\n"
		with self.assertRaises(Stop):
			mail_server.set_loop(self.system, "mail-01", "shop.dk")
		self.assertEqual(self.server.restarts, 0)
		self.assertNotIn(mail_server.LOOP_FILE, self.server.files)

	def test_shown_for_split_delivery_alone(self):
		"""Mail shows loop protection for Relay Non-Local and Relay: a Relay All domain (2dm.dk) had it, red and missing"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		self.assertIn('mailAdmin && mailData.split && MAIL_LOOP_RELAYS.includes(domain.relay) ? el("div", { className: "mail-loop-box" })', source,
		              "only with split delivery turned on for the mail server")
		self.assertIn("splitDeliverySetting(found),", source)
		# A domain's page lists its own rule alone, the file's other lines counted (1.0.222: every domain's were listed)
		self.assertIn("const ruleRows = [...(mine.length ? mine.map(", source)
		self.assertIn("const others = found.rules.length - mine.length;", source)
		self.assertIn('const canAdd = MAIL_LOOP_RELAYS.includes(found.relay)', source)
		self.assertIn('const MAIL_LOOP_RELAYS = ["nonlocal", "relay"];', source)
		self.assertIn('...(mailData.dns ? [dns] : []), ...(loop ? [loop] : []));', source, "DNS first, then loop protection")

	def test_the_google_workspace_guide(self):
		"""Set up Google Workspace (1.0.222): the route to the mail server Harbor uses (its name, port 25) and the rule, each
		box to tick as Google's Admin console names it; from the loop card and the setting"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		guide = source[source.index("function googleSplitSteps("):]
		guide = guide[:guide.index("\n}\n")]
		for words in ("Gmail › Hosts › Add route", "Gmail › Routing › Add rule", 'row("Single host", `${host} : 25`)', "Require secure transport (TLS)", "Inbound messages", "Internal inbound messages",
		              "All inactive and unrecognised accounts", "Add X-Gm-Original-To header", "Add X-Gm-Spam and X-Gm-Phishy headers",
		              "Change the route", "Also reroute spam", 'row("Route", "mailcow")'):
			self.assertIn(words, guide)
		# Split delivery's, not loop protection's: one Split guide…, at the right of the Split delivery section's head alone
		self.assertIn('el("span", { className: "mail-group-actions" }, splitGuideButton(found.host))', source)
		self.assertEqual(source.count("splitGuideButton("), 2, "the button and the section's head")
		self.assertNotIn("Google setup…", source)
		self.assertIn('tonedButton("Split guide…", "info", "blue", () => splitGuide(host, domain))', source)

	def test_one_window_for_both(self):
		"""Split guide… (1.0.222): one window, Google Workspace or Microsoft 365 chosen at its top as segments; Copy and
		Open follow the one shown"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		guide = source[source.index("function splitGuide("):]
		guide = guide[:guide.index("\n}\n")]
		for words in ("googleSplitSteps(host, domain, row, checks, step), microsoftSplitSteps(host, domain, row, step)", 'className: "crontab-seg"',
		              "await copyText(shown.text", "window.open(shown.url", "open.lastChild.textContent = guide.open;", "closeOnly: true"):
			self.assertIn(words, guide)
		self.assertNotIn("wide: true", guide)

	def test_the_microsoft_365_guide(self):
		"""Set up Microsoft 365 (1.0.222): the domain Internal relay, and a connector from Office 365 to the organization's
		mail server with the mail server Harbor uses as its smart host, as Microsoft Learn names them"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		guide = source[source.index("function microsoftSplitSteps("):]
		guide = guide[:guide.index("\n}\n")]
		for words in ("Mail flow › Accepted domains", 'row("Type", "Internal relay")', "Mail flow › Connectors › Add a connector",
		              'row("From", "Office 365")', 'row("To", "Your organization\'s email server")', 'row("Smart host", host)',
		              "Always use Transport Layer Security (TLS)", "https://admin.exchange.microsoft.com/"):
			self.assertIn(words, guide)
		self.assertNotIn("wide: true", guide)

	def test_not_set_up_shows_only_add(self):
		"""No rule for the domain (1.0.222): the card is its head and Add loop rule… alone, not the checks, the file or Read
		again"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		draw = source[source.index("async function drawMailLoop("):]
		draw = draw[:draw.index("\n}\n")]
		alone = draw[draw.index("if (!mine.length) {"):]
		alone = alone[:alone.index("\n\t}\n")]
		self.assertIn('tonedButton("Add loop rule…"', alone)
		for words in ("Read again", "checkRows", "found.file.path", "changed"):
			self.assertNotIn(words, alone)

	def test_the_code_is_a_choice_with_its_text(self):
		"""The loop rule's code (1.0.222): the page's dropdown of the usual codes, each putting its own text in the field,
		which stays as typed once changed; the dialog its normal width"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		change = source[source.index("async function changeMailLoop("):]
		change = change[:change.index("\n}\n")]
		self.assertIn('const code = premiumSelect({ label: "Code"', change)
		self.assertIn("Google Workspace: mx.google.com · Microsoft 365: *.outlook.com", change)
		self.assertIn("if (!text.value.trim() || text.value.trim() === told) text.value = next;", change)
		self.assertNotIn("wide: true", change)
		self.assertIn('["5.1.1", "Recipient address does not exist"]', source)


	def test_relay_shows_always_first(self):
		"""Relay (1.0.222): mailcow's own networks (Always) over the list that may send without a login"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		page = source[source.index("async function showMailRelay("):]
		page = page[:page.index("\n}\n")]
		self.assertLess(page.index('el("strong", { textContent: "Always" })'), page.index('el("strong", { textContent: "May send without a login" })'))

	def test_the_other_mail_server_by_its_service(self):
		"""The loop card's way (1.0.222): Google's and Microsoft's servers named as the service, any other as it is"""
		import subprocess
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		code = source[source.index("const MAIL_SPLIT_GOOGLE"):]
		code = code[:code.index("\n}\n") + 3]
		script = code + """
for (const by of ["mx.google.com", "*.google.com", "mail.protection.outlook.com", "*.outlook.com", "mx.example.com"]) console.log(mailSplitNames(by).join("|"));"""
		out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout.splitlines()
		self.assertEqual(out, ["Google Workspace|Google", "Google Workspace|Google", "Microsoft 365|Microsoft 365", "Microsoft 365|Microsoft 365", "mx.example.com|mx.example.com"])

	def test_setup_of_a_split_mailbox_is_by_hand_without_a_warning(self):
		"""A mailbox's Setup… on a split domain (1.0.222): its autodiscover is the other mail server's, as it should be, so
		no Not automatic yet warning and no DNS check, only that it is set up by hand"""
		source = (Path(__file__).resolve().parents[1] / "admin/static/app.js").read_text()
		setup = source[source.index("function mailboxSetup("):]
		setup = setup[:setup.index("\n}\n")]
		self.assertIn('MAIL_LOOP_RELAYS.includes(mailData.domain.relay)', setup)
		self.assertIn('section("send", "Split delivery"', setup)
		self.assertIn("if (!split) api(`/api/mail/domains/", setup)

if __name__ == "__main__":
	unittest.main()
