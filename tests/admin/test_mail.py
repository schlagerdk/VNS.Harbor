"""Mail in Harbor, from mailcow (phase 15): the server, its answers (a write that failed is answered 200 too), the DNS a
domain needs against what is there, and who keeps which domain and how many mailboxes"""
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
import urllib.error

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

spec = importlib.util.spec_from_file_location("mailcow_under_test", ROOT_DIR / "lib/mailcow.py")
mailcow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mailcow)

SETTINGS = {"host": "mail.example.com", "key": "ABCDEF-123456-ABCDEF-123456"}


class Answer(io.BytesIO):
	def __enter__(self):
		return self

	def __exit__(self, *args):
		return False


def opener(answer, asked=None):
	def call(request, timeout=None):
		if asked is not None:
			asked.append((request.get_method(), request.full_url, request.get_header("X-api-key"), json.loads(request.data) if request.data else None))
		if isinstance(answer, Exception):
			raise answer
		return Answer(json.dumps(answer).encode())
	return call


class ServerTests(unittest.TestCase):
	def test_settings_are_checked_and_the_key_kept(self):
		self.assertEqual(mailcow.validate({"host": "https://Mail.Example.com/", "key": SETTINGS["key"]}), SETTINGS)
		# An empty key keeps the one saved, for the same server only
		self.assertEqual(mailcow.validate({"host": "mail.example.com", "key": ""}, SETTINGS)["key"], SETTINGS["key"])
		with self.assertRaises(ValueError):
			mailcow.validate({"host": "other.example.com", "key": ""}, SETTINGS)
		with self.assertRaises(ValueError):
			mailcow.validate({"host": "not a host", "key": SETTINGS["key"]})
		self.assertEqual(mailcow.shown(SETTINGS), {"configured": True, "host": "mail.example.com", "server": "", "spf": ""})
		# The server in Servers it runs on is shown, never its key (1.0.149)
		self.assertEqual(mailcow.shown({**SETTINGS, "server": "mail-01"})["server"], "mail-01")

	def test_the_key_is_sent_and_a_failed_write_is_told(self):
		asked = []
		mailcow.call(SETTINGS, "POST", "add/mailbox", {"local_part": "a"}, opener=opener([{"type": "success", "msg": ["mailbox_added", "a@x.dk"]}], asked))
		self.assertEqual(asked[0][:3], ("POST", "https://mail.example.com/api/v1/add/mailbox", SETTINGS["key"]))
		# mailcow answers 200 to one that failed: its messages say so
		with self.assertRaises(mailcow.MailcowError) as failed:
			mailcow.call(SETTINGS, "POST", "add/mailbox", {}, opener=opener([{"type": "danger", "msg": "max_mailbox_exceeded"}]))
		self.assertIn("as many mailboxes", str(failed.exception))
		with self.assertRaises(mailcow.MailcowError) as refused:
			mailcow.call(SETTINGS, "GET", "get/domain/all", opener=opener({"type": "error", "msg": "authentication failed"}))
		self.assertIn("API key", str(refused.exception))
		with self.assertRaises(mailcow.MailcowError):
			mailcow.call(SETTINGS, "GET", "get/domain/all", opener=opener(urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}"))))
		# A listing with nothing in it is {}
		self.assertEqual(mailcow.domains(SETTINGS, opener=opener({})), [])

	def test_a_mailbox_on_its_login_off_or_off(self):
		"""mailcow's 1 (on), 2 (its login off, its mail still delivered) and 0 (off)"""
		for sent, kept in ((True, 1), (2, 2), (False, 0), (0, 0)):
			asked = []
			mailcow.edit_mailbox(SETTINGS, "anna@shop.dk", {"active": sent}, opener=opener([{"type": "success", "msg": "mailbox_modified"}], asked))
			self.assertEqual(asked[0][3]["attr"]["active"], kept)
		with self.assertRaises(ValueError):
			mailcow.edit_mailbox(SETTINGS, "anna@shop.dk", {"active": 3})

	def test_a_new_domain_has_its_limits_and_dkim_key(self):
		asked = []
		mailcow.add_domain(SETTINGS, {"domain": "Shop.DK", "mailboxes": 5, "aliases": 20, "quota_mb": 5120, "mailbox_quota_mb": 1024},
		                   opener=opener([{"type": "success", "msg": "domain_added"}], asked))
		body = asked[0][3]
		self.assertEqual((body["domain"], body["mailboxes"], body["quota"], body["maxquota"], body["defquota"], body["key_size"]),
		                 ("shop.dk", 5, 5120, 1024, 1024, 2048))
		with self.assertRaises(ValueError):
			mailcow.domain_limits({"mailboxes": 5, "aliases": 0, "quota_mb": 100, "mailbox_quota_mb": 200})


class MailboxTests(unittest.TestCase):
	def test_a_webmail_login_is_a_login(self):
		"""A mailbox used in webmail (SOGo) alone said Never logged in (1.0.206)"""
		item = mailcow.mailbox_item({"username": "a@shop.dk", "last_imap_login": 0, "last_smtp_login": 0, "last_sogo_login": 1796638000})
		self.assertEqual(item["last_login"], 1796638000)


class PublicAddressTests(unittest.TestCase):
	"""The mail server's addresses as public DNS has them, which SPF is checked against: /etc/hosts may give it its
	inside address (10.10.10.100), where a domain's SPF names the outside one only through an include"""

	def test_the_outside_address_is_found_and_allowed(self):
		from unittest import mock

		answers = {("A", "mail.example.com"): "mail.example.com.\n203.0.113.46\n", ("AAAA", "mail.example.com"): "",
		           ("TXT", "_spf.vendor.example"): '"v=spf1 ip4:198.51.100.0/24 ip4:203.0.113.46 ~all"\n'}
		run = lambda command, **kwargs: type("Done", (), {"stdout": answers.get((command[-2], command[-1]), "")})()
		with mock.patch("socket.getaddrinfo", return_value=[(None, None, None, None, ("10.10.10.100", 0))]):
			resolver = mailcow.Resolver(run)
			self.assertEqual(resolver.addresses("mail.example.com"), {"203.0.113.46"})
			item = mailcow.wanted_records("mail.example.com", "shop.dk", relay="all", include="_spf.example.com")[0]
			self.assertTrue(mailcow.spf_allows('"v=spf1 include:_spf.vendor.example ~all"', item, resolver))
			# Nothing from dig: the system's own lookup
			self.assertEqual(mailcow.Resolver(lambda command, **kwargs: type("Done", (), {"stdout": ""})()).addresses("mail.example.com"), {"10.10.10.100"})

	def test_an_inside_address_from_etc_hosts_is_not_the_servers(self):
		"""systemd-resolved answers dig from /etc/hosts: the server's own ip4 in an SPF was taken for another sender's, and
		kept beside the shared SPF record in what Copy gives"""
		def run(command, **kwargs):
			outside = "@" + mailcow.PUBLIC_RESOLVER in command
			said = {("A", "mail.example.com"): "8.8.4.46\n" if outside else "10.10.10.100\n"}
			return type("Done", (), {"stdout": said.get((command[-2], command[-1]), "")})()
		self.assertEqual(mailcow.Resolver(run).addresses("mail.example.com"), {"8.8.4.46"})
		item = mailcow.wanted_records("mail.example.com", "shop.dk", relay="all", include="_spf.example.com")[0]
		record = '"v=spf1 include:spf.protection.outlook.com ip4:8.8.4.46 -all"'
		checked = mailcow.check_records([item], [{"id": "r1", "type": "TXT", "name": "shop.dk", "content": record}], mailcow.Resolver(run))[0]
		self.assertEqual((checked["state"], checked.get("better")), ("ok", "v=spf1 include:_spf.example.com include:spf.protection.outlook.com -all"))
		# The public resolver out of reach: what this server's own said
		inside = lambda command, **kwargs: type("Done", (), {"stdout": "" if command[4].startswith("@") or command[-2] != "A" else "10.10.10.100\n"})()
		self.assertEqual(mailcow.Resolver(inside).addresses("mail.example.com"), {"10.10.10.100"})


class SharedSpfTests(unittest.TestCase):
	"""A shared SPF record beside the mail server (_spf.example.com) is what each domain includes, as the user's own
	domains do: v=spf1 include:_spf.example.com -all (1.0.207)"""
	class Fake:
		def __init__(self, records):
			self.records = records

		def addresses(self, host):
			return {"192.0.2.46"}

		def txt(self, name):
			return self.records.get(name, [])

	def test_the_shared_record_is_found_where_it_lets_the_server_send(self):
		mailcow.SPF_INCLUDE.update(host="", until=0, found="")
		fake = self.Fake({"_spf.example.com": ['"v=spf1 a:mail.example.com -all"']})
		self.assertEqual(mailcow.spf_include("mail.example.com", fake, now=1000), "_spf.example.com")
		mailcow.SPF_INCLUDE.update(host="", until=0, found="")
		other = self.Fake({"_spf.example.com": ['"v=spf1 ip4:198.51.100.0/24 -all"']})
		self.assertEqual(mailcow.spf_include("mail.example.com", other, now=1000), "", "one that does not let the server send is not offered")
		mailcow.SPF_INCLUDE.update(host="", until=0, found="")
		self.assertEqual(mailcow.spf_include("mail.example.com", self.Fake({}), now=1000), "")

	def test_one_chosen_in_the_settings_is_used_once_it_lets_the_server_send(self):
		key = "a" * 40
		settings = mailcow.validate({"host": "mail.example.org", "key": key, "spf": "include:_SPF.Example.org."})
		self.assertEqual(settings["spf"], "_spf.example.org")
		self.assertNotIn("spf", mailcow.validate({"host": "mail.example.org", "key": key, "spf": ""}))
		with self.assertRaises(ValueError):
			mailcow.validate({"host": "mail.example.org", "key": key, "spf": "not a name"})
		self.assertEqual(mailcow.spf_include("mail.example.org", self.Fake({}), now=1000, chosen="_spf.example.org"), "_spf.example.org")
		mailcow.check_spf_include("_spf.example.org", "mail.example.org", self.Fake({"_spf.example.org": ['"v=spf1 a:mail.example.org -all"']}))
		for records in ({}, {"_spf.example.org": ['"v=spf1 ip4:198.51.100.0/24 -all"']}):
			with self.assertRaises(ValueError):
				mailcow.check_spf_include("_spf.example.org", "mail.example.org", self.Fake(records))

	def test_each_domain_includes_it_mailboxes_or_relay(self):
		for relay in ("", "all"):
			item = next(entry for entry in mailcow.wanted_records("mail.example.com", "shop.dk", relay=relay, include="_spf.example.com") if entry["kind"] == "spf")
			self.assertEqual(item["content"], "v=spf1 include:_spf.example.com -all")
			fake = self.Fake({"_spf.example.com": ['"v=spf1 a:mail.example.com -all"']})
			states = mailcow.check_records([item], [{"id": "1", "type": "TXT", "name": "shop.dk", "content": '"v=spf1 +a +mx -all"'}], fake)
			self.assertEqual(states[0]["state"], "differs")
			# Fixed, its other senders stay
			self.assertEqual(mailcow.record_body(item, {"content": '"v=spf1 +a +mx -all"'})["content"], '"v=spf1 include:_spf.example.com +a +mx -all"')


class DnsTests(unittest.TestCase):
	def wanted(self):
		return mailcow.wanted_records("mail.example.com", "shop.dk", {"selector": "dkim", "txt": "v=DKIM1;k=rsa;t=s;s=email;p=ABC"})

	def test_each_record_against_what_is_there(self):
		current = [
			{"id": "1", "type": "MX", "name": "shop.dk", "content": "mail.example.com"},
			{"id": "2", "type": "A", "name": "autodiscover.shop.dk", "content": "192.0.2.1"},
			{"id": "3", "type": "TXT", "name": "shop.dk", "content": '"v=spf1 include:_spf.example.net -all"'},
			{"id": "4", "type": "TXT", "name": "dkim._domainkey.shop.dk", "content": '"v=DKIM1;k=rsa;" "t=s;s=email;p=ABC"'},
		]
		states = {item["kind"]: item["state"] for item in mailcow.check_records(self.wanted(), current)}
		# An SPF record that only includes another sender does not let this server send: it differs
		self.assertEqual(states, {"mx": "ok", "autodiscover": "differs", "autoconfig": "missing", "srv": "missing",
		                          "spf": "differs", "dmarc": "missing", "dkim": "ok"})
		# An SPF record without the mail server is fixed by adding mx, keeping its other senders
		spf = next(item for item in self.wanted() if item["kind"] == "spf")
		body = mailcow.record_body(spf, {"content": '"v=spf1 include:_spf.example.net -all"'})
		self.assertEqual(body["content"], '"v=spf1 mx include:_spf.example.net -all"')
		srv = mailcow.record_body(next(item for item in self.wanted() if item["kind"] == "srv"))
		self.assertEqual(srv["data"], {"priority": 0, "weight": 1, "port": 443, "target": "mail.example.com"})
		cname = mailcow.record_body(next(item for item in self.wanted() if item["kind"] == "autodiscover"))
		self.assertFalse(cname["proxied"])


class SpfTests(unittest.TestCase):
	def test_the_server_is_let_send_by_its_address_or_an_include(self):
		"""An SPF record lets the mailcow server send by its address in an ip4 range, or through an include that does
		(followed): not only by its name"""
		class Fake:
			def addresses(self, host):
				return {"192.0.2.46"}

			def txt(self, name):
				return {"_spf.shop.dk": ['"v=spf1 ip4:192.0.2.0/24 -all"'], "loop.shop.dk": ['"v=spf1 include:loop.shop.dk -all"']}.get(name, [])
		item = next(entry for entry in mailcow.wanted_records("mail.example.com", "shop.dk", relay="all") if entry["kind"] == "spf")
		allows = lambda text: mailcow.spf_allows(text, item, Fake())
		self.assertTrue(allows('"v=spf1 ip4:192.0.2.46 include:spf.protection.outlook.com -all"'))
		self.assertTrue(allows('"v=spf1 include:_spf.shop.dk" " ~all"'))
		self.assertTrue(allows("v=spf1 a:mail.example.com -all"))
		# Its mx is its own mail server (a relay domain), a range it is not in, one only refused (-), and an include
		# that leads back to itself (followed once)
		self.assertFalse(allows("v=spf1 mx ip4:198.51.100.0/24 -ip4:192.0.2.46 -all"))
		self.assertFalse(allows("v=spf1 include:loop.shop.dk -all"))


class DkimTests(unittest.TestCase):
	def test_the_same_key_with_other_tags_is_the_same(self):
		"""mailcow's v=DKIM1;k=rsa;t=s;s=email;p=… and a record of the same key without t and s, in parts with spaces, are
		the same; another key is not"""
		wanted = mailcow.wanted_records("mail.example.com", "shop.dk", {"selector": "dkim", "txt": "v=DKIM1;k=rsa;t=s;s=email;p=MIIBAQAB"}, relay="all")
		state = lambda content: {item["kind"]: item["state"] for item in mailcow.check_records(wanted, [
			{"id": "1", "type": "TXT", "name": "dkim._domainkey.shop.dk", "content": content}])}["dkim"]
		self.assertEqual(state('"v=DKIM1; k=rsa; p=MIIB" "AQAB"'), "ok")
		self.assertEqual(state('"v=DKIM1; p=MIIBAQAB"'), "ok")
		self.assertEqual(state('"v=DKIM1; k=rsa; p=MIIBOTHER"'), "differs")


class PublicDnsTests(unittest.TestCase):
	def test_a_domain_kept_elsewhere_is_checked_in_public_dns(self):
		"""Not in the Cloudflare account: what dig says now is checked as Cloudflare's records are"""
		from types import SimpleNamespace
		said = {("MX", "shop.dk"): "10 mail.example.com.\n", ("TXT", "shop.dk"): '"v=spf1 mx ~all"\n',
		        ("CNAME", "autodiscover.shop.dk"): "", ("A", "autodiscover.shop.dk"): "other.example.net.\n192.0.2.4\n",
		        ("SRV", "_autodiscover._tcp.shop.dk"): "0 1 443 mail.example.com.\n", ("TXT", "_dmarc.shop.dk"): ""}
		run = lambda argv, **kwargs: SimpleNamespace(stdout=said.get((argv[-2], argv[-1]), ""))
		wanted = [item for item in mailcow.wanted_records("mail.example.com", "shop.dk") if item["kind"] != "autoconfig"]
		states = {item["kind"]: item["state"] for item in mailcow.check_records(wanted, mailcow.public_records(wanted, run=run))}
		self.assertEqual(states, {"mx": "ok", "autodiscover": "differs", "srv": "ok", "spf": "ok", "dmarc": "missing"})
		# Without dig: nothing to check with
		def missing(argv, **kwargs):
			raise OSError("no dig")
		self.assertIsNone(mailcow.public_records(wanted, run=missing))


class MailFixTests(unittest.TestCase):
	def test_missing_records_are_made_and_one_of_another_type_replaced(self):
		"""Make missing makes those that are not there; Fix replaces one that differs, an A record where the CNAME goes
		taken out first (a CNAME stands alone). What Harbor made is kept, to take it out with the domain"""
		import ast
		import os
		import tempfile
		import threading
		from unittest import mock
		app = ROOT_DIR / "admin/app.py"
		nodes = [node for node in ast.parse(app.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in ("mail_dns", "mail_fix", "mail_dns_made", "mail_record_body", "mail_dns_undo", "mail_dns_kind", "dns_keeper")
		         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("MAIL_DNS_KEPT", "MAIL_DNS_MAILBOXES_ONLY")]
		current = [{"id": "a1", "type": "A", "name": "autodiscover.shop.dk", "content": "192.0.2.1"}]
		cloudflare = mock.Mock(records=lambda settings, zone: current, create=mock.Mock(side_effect=lambda s, z, body: {"id": "new-" + body["name"]}),
		                       delete=mock.Mock(), update=mock.Mock())
		with tempfile.TemporaryDirectory() as folder:
			ns = {"json": json, "os": os, "MAIL_LOCK": threading.Lock(), "MAIL_DNS": os.path.join(folder, "mail-dns.json"), "audit": lambda message: None,
			      "_mailcow": mock.Mock(dkim=lambda settings, name: None, domain=lambda settings, name: {"relay": ""}, pending_dkim=lambda name: None,
			                            wanted_records=mailcow.wanted_records, check_records=mailcow.check_records, spf_include=lambda host, chosen="": chosen,
			                            record_body=mailcow.record_body),
			      "_cloudflare": cloudflare, "mail_zone": lambda name: ({"token": "t"}, {"id": "z1", "name": "shop.dk"}),
			      "is_admin": lambda: True, "CLOUDFLARE_LOCKS": os.path.join(folder, "locks.json")}
			exec(compile(ast.Module(body=nodes, type_ignores=[]), str(app), "exec"), ns)
			done = ns["mail_fix"](SETTINGS, "shop.dk")
			# The differing one is left without replace: only the missing ones are made
			self.assertNotIn("Made CNAME autodiscover.shop.dk", done)
			self.assertIn("Made MX shop.dk", done)
			cloudflare.delete.assert_not_called()
			ns["mail_fix"](SETTINGS, "shop.dk", ["autodiscover"], replace=True)
			cloudflare.delete.assert_called_once_with({"token": "t"}, "z1", "a1")
			kept = {entry["id"]: entry for entry in ns["mail_dns_made"]("shop.dk")}
			# One it made: taken out with the domain; the A record it replaced: kept as it was, to be made again
			self.assertIsNone(kept["new-shop.dk"]["before"])
			self.assertEqual((kept["new-autodiscover.shop.dk"]["before"]["content"], kept["new-autodiscover.shop.dk"]["replaced"]), ("192.0.2.1", True))
			cloudflare.delete.reset_mock()
			out, back, undone = ns["mail_dns_undo"]({"token": "t"}, {"id": "z1"}, list(kept.values()))
			self.assertEqual(back, 1)
			# What each is for is kept with it: the domain's SPF stays when the domain goes, and a relay domain loses
			# only what mailboxes here need
			self.assertEqual(kept["new-autodiscover.shop.dk"]["kind"], "autodiscover")
			self.assertEqual(ns["mail_dns_kind"]({"id": "x", "before": {"content": '"v=spf1 mx -all"'}}), "spf")
			self.assertEqual(ns["mail_dns_kind"]({"id": "x", "before": None}), "")
			self.assertIn("spf", ns["MAIL_DNS_KEPT"])
			self.assertEqual(set(ns["MAIL_DNS_MAILBOXES_ONLY"]), {"mx", "autodiscover", "autoconfig", "srv"})
			cloudflare.create.assert_called_with({"token": "t"}, "z1", {"type": "A", "name": "autodiscover.shop.dk", "ttl": 1, "content": "192.0.2.1", "proxied": False})
			# A user who keeps the zone: a record an administrator locked is left, and said so
			cloudflare.reset_mock()
			cloudflare.is_locked.return_value = True
			ns["is_admin"] = lambda: False
			current[:] = [{"id": "a2", "type": "A", "name": "autoconfig.shop.dk", "content": "192.0.2.2"}]
			done = ns["mail_fix"](SETTINGS, "shop.dk", ["autoconfig"], replace=True)
			self.assertEqual(done, ["Left CNAME autoconfig.shop.dk: it is locked, an administrator changes it"])
			cloudflare.delete.assert_not_called()


class DkimConvertTests(unittest.TestCase):
	"""A key with mailcow's selector (dkim) made anew as Harbor's (vns): the new record first, then the key in mailcow,
	then the old key's record out; a refusal by mailcow takes the new record out again"""

	def setUp(self):
		import ast
		import os
		import tempfile
		import threading
		from unittest import mock
		app = ROOT_DIR / "admin/app.py"
		nodes = [node for node in ast.parse(app.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in ("mail_dkim_convert", "mail_dns_made", "mail_record_body", "mail_dns_undo", "dns_keeper")]
		self.folder = tempfile.TemporaryDirectory()
		self.addCleanup(self.folder.cleanup)
		self.order = []
		self.current = [{"id": "old1", "type": "TXT", "name": "dkim._domainkey.shop.dk", "content": '"v=DKIM1;k=rsa;t=s;s=email;p=OLD"'},
		                {"id": "other", "type": "TXT", "name": "dkim._domainkey.shop.dk", "content": '"v=DKIM1;k=rsa;p=THEIRS"'}]
		self.cloudflare = mock.Mock(records=lambda settings, zone: self.current, CloudflareError=type("CloudflareError", (Exception,), {}),
		                            create=mock.Mock(side_effect=lambda s, z, body: self.order.append(("create", body["name"])) or {"id": "new1"}),
		                            delete=mock.Mock(side_effect=lambda s, z, record: self.order.append(("delete", record))))
		self.mailcow = mock.Mock(DKIM_SELECTOR=mailcow.DKIM_SELECTOR, MailcowError=mailcow.MailcowError, dkim_txt=mailcow.dkim_txt, dkim_key=mailcow.dkim_key, ascii_host=mailcow.ascii_host,
		                         record_body=mailcow.record_body, dkim=lambda settings, name: {"selector": "dkim", "txt": "v=DKIM1;k=rsa;t=s;s=email;p=OLD"},
		                         new_dkim_key=lambda: ("-----BEGIN PRIVATE KEY-----\nX\n-----END PRIVATE KEY-----\n", "NEW"),
		                         import_dkim=mock.Mock(side_effect=lambda settings, name, private: self.order.append(("import", name))))
		self.ns = {"json": json, "os": os, "MAIL_LOCK": threading.Lock(), "MAIL_DNS": os.path.join(self.folder.name, "mail-dns.json"), "audit": lambda message: None,
		           "_mailcow": self.mailcow, "_cloudflare": self.cloudflare, "mail_zone": lambda name: ({"token": "t"}, {"id": "z1", "name": "shop.dk"})}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(app), "exec"), self.ns)

	def test_the_new_record_comes_first_and_only_the_old_key_goes(self):
		self.assertEqual(mailcow.DKIM_SELECTOR, "vns")
		steps = self.ns["mail_dkim_convert"](SETTINGS, "shop.dk")
		self.assertEqual(self.order, [("create", "vns._domainkey.shop.dk"), ("import", "shop.dk"), ("delete", "old1")])
		self.cloudflare.create.assert_called_once_with({"token": "t"}, "z1", {"type": "TXT", "name": "vns._domainkey.shop.dk", "content": '"v=DKIM1;k=rsa;t=s;s=email;p=NEW"', "ttl": 1})
		self.assertIn("Took out TXT dkim._domainkey.shop.dk with the old key", steps)
		# The new record is Harbor's: taken out with the domain
		self.assertEqual(self.ns["mail_dns_made"]("shop.dk"), [{"id": "new1", "kind": "dkim", "before": None}])

	def test_a_refusal_by_mailcow_takes_the_new_record_out(self):
		self.mailcow.import_dkim.side_effect = mailcow.MailcowError("refused")
		with self.assertRaises(mailcow.MailcowError):
			self.ns["mail_dkim_convert"](SETTINGS, "shop.dk")
		self.assertEqual(self.order, [("create", "vns._domainkey.shop.dk"), ("delete", "new1")])
		self.assertEqual(self.ns["mail_dns_made"]("shop.dk"), [])

	def test_a_key_with_vns_already_is_left(self):
		self.mailcow.dkim = lambda settings, name: {"selector": "vns", "txt": "v=DKIM1;p=A"}
		with self.assertRaises(ValueError):
			self.ns["mail_dkim_convert"](SETTINGS, "shop.dk")
		self.assertEqual(self.order, [])

	def test_a_new_key_and_its_import(self):
		private, public = mailcow.new_dkim_key(1024)
		self.assertIn("PRIVATE KEY", private)
		self.assertTrue(public.startswith("MI") and "-" not in public)
		asked = []
		mailcow.import_dkim(SETTINGS, "Shop.dk", private, opener=opener([{"type": "success", "msg": ["dkim_added", "shop.dk"]}], asked))
		self.assertEqual(asked[0][1], "https://mail.example.com/api/v1/add/dkim_import")
		self.assertEqual({key: value for key, value in asked[0][3].items() if key != "private_key_file"}, {"domain": "shop.dk", "dkim_selector": "vns", "overwrite_existing": 1})


class DkimPendingTests(unittest.TestCase):
	"""A domain whose DNS is kept elsewhere: a new key made ready beside the old one, its record wanted with it, and kept
	as a secret until it is switched to"""

	def test_a_key_made_ready_is_kept_and_wanted_beside_the_old(self):
		import os
		import tempfile
		with tempfile.TemporaryDirectory() as folder:
			self.assertIsNone(mailcow.pending_dkim("shop.dk", folder))
			mailcow.save_pending_dkim("Shop.dk", "PRIVATE", "NEW", folder)
			self.assertEqual(os.stat(os.path.join(folder, "shop.dk.json")).st_mode & 0o777, 0o600)
			pending = mailcow.pending_dkim("shop.dk", folder)
			self.assertEqual((pending["selector"], pending["private"], pending["txt"]), ("vns", "PRIVATE", "v=DKIM1;k=rsa;t=s;s=email;p=NEW"))
			old = {"selector": "dkim", "txt": "v=DKIM1;k=rsa;t=s;s=email;p=OLD"}
			wanted = {item["kind"]: item for item in mailcow.wanted_records("mail.example.com", "shop.dk", old, "all", pending)}
			self.assertEqual((wanted["dkim"]["name"], wanted["dkim_new"]["name"]), ("dkim._domainkey.shop.dk", "vns._domainkey.shop.dk"))
			# Its record checked as the old one is: there with the new key, it is right
			checked = {item["kind"]: item["state"] for item in mailcow.check_records(list(wanted.values()), [
				{"id": "", "type": "TXT", "name": "vns._domainkey.shop.dk", "content": '"v=DKIM1;k=rsa;t=s;s=email;p=NEW"'}])}
			self.assertEqual((checked["dkim"], checked["dkim_new"]), ("missing", "ok"))
			# Once switched to (the key in mailcow is vns), it is the domain's only DKIM record
			now = {"selector": "vns", "txt": pending["txt"]}
			self.assertEqual([item["kind"] for item in mailcow.wanted_records("mail.example.com", "shop.dk", now, "all", pending)], ["spf", "dmarc", "dkim"])
			mailcow.drop_pending_dkim("shop.dk", folder)
			self.assertIsNone(mailcow.pending_dkim("shop.dk", folder))


class SpfByNameTests(unittest.TestCase):
	"""An SPF right by the server's own address (ip4:185.150.199.46): told, and put by the server's name, every other
	sender kept; one that has it only in a range or through an include is not"""

	def resolver(self):
		return type("R", (), {"addresses": lambda self, host: {"185.150.199.46"}, "txt": lambda self, name: ["v=spf1 ip4:185.150.199.46 -all"]})()

	def test_the_address_named_is_put_by_name(self):
		item = mailcow.wanted_records("mail.example.com", "shop.dk", relay="all")[0]
		self.assertEqual(item["kind"], "spf")
		resolver = self.resolver()
		record = '"v=spf1 ip4:185.150.199.46 include:_spf.google.com ~all"'
		self.assertEqual(mailcow.spf_addresses_named(record, item, resolver), ["ip4:185.150.199.46"])
		# In a range or through an include: right, but nothing to put by name
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 ip4:185.150.199.0/24 ~all"', item, self.resolver()), [])
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 include:_spf.example.net ~all"', item, self.resolver()), [])
		self.assertEqual(mailcow.spf_named(record, ["ip4:185.150.199.46"], "a:mail.example.com"), "v=spf1 a:mail.example.com include:_spf.google.com ~all")
		# Its name there already: the address only taken out
		self.assertEqual(mailcow.spf_named("v=spf1 a:mail.example.com ip4:185.150.199.46 -all", ["ip4:185.150.199.46"], "a:mail.example.com"), "v=spf1 a:mail.example.com -all")
		checked = mailcow.check_records([item], [{"id": "r1", "type": "TXT", "name": "shop.dk", "content": record}], self.resolver())[0]
		self.assertEqual((checked["state"], checked["by_address"], checked["by_address_id"]), ("ok", ["ip4:185.150.199.46"], "r1"))

	def test_the_server_by_name_or_address_is_put_by_the_shared_record(self):
		# Where there is the shared SPF record, the server by its own name or address is put by it, the rest kept
		item = mailcow.wanted_records("mail.example.com", "shop.dk", relay="all", include="_spf.example.com")[0]
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 a:mail.example.com ~all"', item, self.resolver()), ["a:mail.example.com"])
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 ip4:185.150.199.46 a:Mail.Example.com. -all"', item, self.resolver()),
		                 ["ip4:185.150.199.46", "a:Mail.Example.com."])
		self.assertEqual(mailcow.spf_named("v=spf1 a:mail.example.com include:_spf.google.com ~all", ["a:mail.example.com"], item["allow"]),
		                 "v=spf1 include:_spf.example.com include:_spf.google.com ~all")
		# Already through the shared record, or another server by name: nothing to change
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 include:_spf.example.com -all"', item, self.resolver()), [])
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 a:other.example.net ~all"', item, self.resolver()), [])
		# Right as it is, and the record as it had better be said with it
		record = '"v=spf1 include:spf.protection.outlook.com ip4:185.150.199.46 -all"'
		checked = mailcow.check_records([item], [{"id": "r1", "type": "TXT", "name": "shop.dk", "content": record}], self.resolver())[0]
		self.assertEqual((checked["state"], checked["better"]), ("ok", "v=spf1 include:_spf.example.com include:spf.protection.outlook.com -all"))
		# Without the shared record, a:mail.example.com is what Harbor writes itself
		plain = mailcow.wanted_records("mail.example.com", "shop.dk", relay="all")[0]
		self.assertEqual(mailcow.spf_addresses_named('"v=spf1 a:mail.example.com ~all"', plain, self.resolver()), [])


class UnicodeNameTests(unittest.TestCase):
	def test_cloudflare_names_with_letters_are_mailcows_punycode(self):
		"""tømrerentreprisen.dk: Cloudflare gives its zone and records with æ, ø and å as they read, mailcow the punycode.
		Compared as they were, its zone was not found (its DNS checked in public DNS, Add to mail… shown though it was in
		mailcow) and its records were missing (1.0.125)"""
		self.assertEqual(mailcow.ascii_host("TØMRERentreprisen.dk."), "xn--tmrerentreprisen-lxb.dk")
		self.assertEqual(mailcow.ascii_host("_dmarc.tømrerentreprisen.dk"), "_dmarc.xn--tmrerentreprisen-lxb.dk")
		name = mailcow.domain_name("tømrerentreprisen.dk")
		wanted = mailcow.wanted_records("mail.example.com", name, {"selector": "vns", "txt": "v=DKIM1;k=rsa;p=ABC"}, relay="all")
		current = [{"id": "1", "type": "TXT", "name": "tømrerentreprisen.dk", "content": '"v=spf1 a:mail.example.com ~all"'},
				   {"id": "2", "type": "TXT", "name": "_dmarc.tømrerentreprisen.dk", "content": '"v=DMARC1; p=quarantine"'},
				   {"id": "3", "type": "TXT", "name": "vns._domainkey.tømrerentreprisen.dk", "content": '"v=DKIM1;k=rsa;p=ABC"'}]
		resolver = type("R", (), {"addresses": lambda self, host: set(), "txt": lambda self, name: []})()
		states = {item["kind"]: item["state"] for item in mailcow.check_records(wanted, current, resolver)}
		self.assertEqual(states, {"spf": "ok", "dmarc": "ok", "dkim": "ok"})


class AliasDomainTests(unittest.TestCase):
	"""Another name of a domain: made with Harbor's DKIM selector, listed by its domain, and its key deleted with it
	(mailcow leaves it)"""

	def test_made_listed_and_deleted_with_its_key(self):
		asked = []
		made = mailcow.add_alias_domain(SETTINGS, "Example.NET", "shop.dk", opener=opener([{"type": "success", "msg": ["aliasd_added", "example.net"]}], asked))
		self.assertEqual(made, "example.net")
		self.assertEqual(asked[0][1], "https://mail.example.com/api/v1/add/alias-domain")
		self.assertEqual(asked[0][3], {"alias_domain": "example.net", "target_domain": "shop.dk", "active": 1, "dkim_selector": "vns", "key_size": 2048})
		with self.assertRaises(ValueError):
			mailcow.add_alias_domain(SETTINGS, "shop.dk", "shop.dk", opener=opener([]))
		listing = [{"alias_domain": "example.net", "target_domain": "shop.dk", "active_int": 1}, {"alias_domain": "other.dk", "target_domain": "else.dk", "active": 0}]
		self.assertEqual(mailcow.alias_domains(SETTINGS, "shop.dk", opener=opener(listing)), [{"domain": "example.net", "target": "shop.dk", "active": 1}])
		self.assertEqual(len(mailcow.alias_domains(SETTINGS, opener=opener(listing))), 2)
		self.assertEqual(mailcow.alias_domains(SETTINGS, "shop.dk", opener=opener({})), [])
		asked = []
		mailcow.delete_alias_domain(SETTINGS, "example.net", opener=opener([{"type": "success", "msg": "ok"}], asked))
		self.assertEqual([(url.rsplit("/", 2)[-2:], body) for _method, url, _key, body in asked],
		                 [(["delete", "alias-domain"], ["example.net"]), (["delete", "dkim"], ["example.net"])])
		# A relay domain refused by mailcow, said in words
		with self.assertRaises(mailcow.MailcowError) as refused:
			mailcow.add_alias_domain(SETTINGS, "example.net", "relay.dk", opener=opener([{"type": "danger", "msg": ["targetd_relay_domain", "relay.dk"]}]))
		self.assertIn("relay domain", str(refused.exception))

	def test_an_alias_is_changed(self):
		"""Edit… on an alias (1.0.225): its address and where it goes, in lower case and each once"""
		asked = []
		changed = mailcow.edit_alias(SETTINGS, "shop.dk", 7, {"local_part": "Home", "goto": "Anna@shop.dk, bo@example.net,anna@shop.dk"},
		                             opener=opener([{"type": "success", "msg": ["alias_modified", "home@shop.dk"]}], asked))
		self.assertEqual(changed, "home@shop.dk")
		self.assertEqual(asked[0][1], "https://mail.example.com/api/v1/edit/alias")
		self.assertEqual(asked[0][3], {"items": ["7"], "attr": {"address": "home@shop.dk", "goto": "anna@shop.dk,bo@example.net"}})
		with self.assertRaises(ValueError):
			mailcow.edit_alias(SETTINGS, "shop.dk", 7, {"local_part": "home", "goto": ""}, opener=opener([]))
		self.assertEqual(mailcow.alias_fields("shop.dk", {"local_part": "", "goto": "anna@shop.dk"})[0], "@shop.dk")


class RspamdTests(unittest.TestCase):
	def test_its_counts_and_latest_messages(self):
		answers = {"rspamd-stats": {"version": "3.12.1", "uptime": 90000, "scanned": 300, "spam_count": 44, "ham_count": 256,
		                            "actions": {"reject": 38, "no action": 255, "greylist": 1}},
		           "rspamd-history/1000": [{"unix_time": 1794334338, "action": "reject", "score": 17.5, "required_score": 15, "sender_mime": "spam@example.net",
		                                   "rcpt_mime": ["anna@shop.dk"], "subject": "Win", "ip": "192.0.2.9", "user": "unknown", "size": 2048,
		                                   "symbols": {"BAYES_SPAM": {"score": 5.1}, "DMARC_POLICY_ALLOW": {"score": -0.5}, "R_SPF_ALLOW": {"score": 0}, "URIBL": {"score": 7.5}}}]}

		def call(request, timeout=None):
			return Answer(json.dumps(next(value for key, value in answers.items() if request.full_url.endswith(key))).encode())
		found = mailcow.rspamd(SETTINGS, opener=call)
		self.assertEqual((found["scanned"], found["spam"], found["actions"]["reject"], found["actions"]["add header"]), (300, 44, 38, 0))
		message = found["history"][0]
		self.assertEqual((message["action"], message["score"], message["to"]), ("reject", 17.5, ["anna@shop.dk"]))
		# What weighed most first, either way; one that weighed nothing left out
		self.assertEqual([symbol["name"] for symbol in message["symbols"]], ["URIBL", "BAYES_SPAM", "DMARC_POLICY_ALLOW"])

	def test_one_action_is_looked_for_in_all_rspamd_keeps(self):
		"""Reject chosen found none in the latest 100 though 305 were rejected: an action is looked for in all Rspamd keeps
		(1000), only those it did so given back (1.0.132)"""
		asked = []
		kept = [{"unix_time": 1, "action": "no action"}] * 150 + [{"unix_time": 2, "action": "reject", "subject": "Spam"}] * 3

		def call(request, timeout=None):
			asked.append(request.full_url)
			return Answer(json.dumps({"actions": {"reject": 305}} if request.full_url.endswith("rspamd-stats") else kept).encode())
		found = mailcow.rspamd(SETTINGS, opener=call, action="reject")
		self.assertTrue(any(url.endswith("rspamd-history/1000") for url in asked))
		self.assertEqual((len(found["history"]), found["searched"], {item["action"] for item in found["history"]}), (3, 153, {"reject"}))
		# How many of each there are to show, so an action with none is no filter; the latest 100 without an action
		self.assertEqual((found["kept"]["reject"], found["kept"]["no action"], found["kept"]["greylist"]), (3, 150, 0))
		self.assertEqual(len(mailcow.rspamd(SETTINGS, opener=call)["history"]), 100)
		with self.assertRaises(ValueError):
			mailcow.rspamd(SETTINGS, opener=call, action="anything")


	def test_the_latest_messages_are_cleared_with_rspamds_password(self):
		"""Clear on Rspamd (1.0.148): its controller's historyreset through mailcow's /rspamd/, with the password of
		Rspamd's own UI (mailcow's API cannot); a wrong one is said as such"""
		asked = []

		def call(request, timeout=None):
			asked.append((request.get_method(), request.full_url, request.get_header("Password")))
			if request.get_header("Password") != "right":
				raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"Unauthorized"}'))
			return Answer(b'{"success":true}')
		mailcow.rspamd_clear(SETTINGS, "right", opener=call)
		# The latest messages, and what it did with its counts (1.0.149: the counts were left)
		self.assertEqual(asked, [("POST", "https://mail.example.com/rspamd/historyreset", "right"), ("POST", "https://mail.example.com/rspamd/statreset", "right")])
		with self.assertRaises(mailcow.RspamdPasswordError):
			mailcow.rspamd_clear(SETTINGS, "wrong", opener=call)

	def test_a_subject_is_shown_as_sent(self):
		"""SOGo's notices came as \\"Personlig kalender\\" has been created: Rspamd keeps a quote escaped (1.0.225)"""
		self.assertEqual(mailcow.rspamd_subject('\\"Personlig kalender\\" has been created'), '"Personlig kalender" has been created')
		self.assertEqual(mailcow.rspamd_subject(None), "")

	def test_a_sender_is_told_by_what_harbor_knows_of_it(self):
		"""Google's mail-ed1-f69.google.com stood in a Harbor server's colour, and mailcow's own SOGo as a bare address
		(1.0.225): mailcow inside is named, a reverse DNS name is not one of Harbor's servers"""
		import ast
		import ipaddress
		source = (ROOT_DIR / "admin/app.py").read_text()
		tree = ast.parse(source)
		body = [node for node in tree.body if (isinstance(node, ast.FunctionDef) and node.name == "mailcow_inside")
		        or (isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "MAILCOW_NETWORK")]
		scope = {"ipaddress": ipaddress}
		exec(compile(ast.Module(body=body, type_ignores=[]), "app.py", "exec"), scope)
		self.assertTrue(scope["mailcow_inside"]("172.22.1.248"))
		self.assertFalse(scope["mailcow_inside"]("209.85.208.69"))
		self.assertFalse(scope["mailcow_inside"](""))
		self.assertIn('item["sender"] = "harbor" if item["server"] else "mailcow" if mailcow_inside(ip) else "dns" if others.get(ip) else ""', source)
		script = (ROOT_DIR / "admin/static/app.js").read_text()
		self.assertIn('if (item.server && item.sender !== "dns") {', script, "only Harbor's own in a server's colour")

	def test_rspamds_password_is_kept_with_the_server(self):
		"""Saving the mailcow server again keeps Rspamd's password, unless it is another server"""
		current = {**SETTINGS, "rspamd_password": "secret"}
		self.assertEqual(mailcow.validate({"host": "mail.example.com", "key": ""}, current)["rspamd_password"], "secret")
		self.assertNotIn("rspamd_password", mailcow.validate({"host": "other.example.com", "key": SETTINGS["key"]}, current))
		self.assertNotIn("rspamd_password", mailcow.shown(current))

	def test_split_delivery_is_kept_with_the_server(self):
		"""Split delivery with Google, turned on for the mail server (1.0.222), stays when its settings are saved again"""
		current = {**SETTINGS, "split_delivery": True}
		self.assertTrue(mailcow.validate({"host": "mail.example.com", "key": ""}, current)["split_delivery"])
		self.assertNotIn("split_delivery", mailcow.validate({"host": "other.example.com", "key": SETTINGS["key"]}, current))


class MailServerTests(unittest.TestCase):
	"""The mail server's day to day from Harbor (1.0.149): its queue, quarantine, logs, bans, rate limits and spam filter"""

	def test_the_queue_and_what_is_done_to_it(self):
		answer = [{"queue_name": "deferred", "queue_id": "B98C6260CA1", "arrival_time": 1796120000, "message_size": 2048, "sender": "shop@example.com",
		           "recipients": [{"address": "anna@example.org", "delay_reason": "connect to mx.example.org[192.0.2.9]:25: Connection timed out"}]},
		          {"queue_name": "active", "queue_id": "4C1E8260D02", "arrival_time": 1796120100, "message_size": 1024, "sender": "", "recipients": []}]
		found = mailcow.queue(SETTINGS, opener=opener(answer))
		self.assertEqual([item["id"] for item in found], ["4C1E8260D02", "B98C6260CA1"], "newest first")
		self.assertIn("timed out", found[1]["recipients"][0]["reason"])
		asked = []
		mailcow.queue_action(SETTINGS, "hold", ["B98C6260CA1", "x; rm"], opener=opener({"type": "success"}, asked))
		mailcow.queue_action(SETTINGS, "delete", ["B98C6260CA1"], opener=opener({"type": "success"}, asked))
		mailcow.queue_action(SETTINGS, "flush", opener=opener({"type": "success"}, asked))
		self.assertEqual([(url.rsplit("/v1/", 1)[1], body) for _method, url, _key, body in asked],
		                 [("edit/mailq", {"items": ["B98C6260CA1"], "attr": {"action": "hold"}}), ("delete/mailq", ["B98C6260CA1"]),
		                  ("edit/mailq", {"items": [], "attr": {"action": "flush"}})])
		with self.assertRaises(ValueError):
			mailcow.queue_action(SETTINGS, "deliver", ["not ok!"], opener=opener({}))

	def test_the_queue_says_each_mails_subject(self):
		"""Read from each mail itself (postcat), as the queue's listing has none; decoded, and none where it cannot be read"""
		listing = [{"queue_name": "deferred", "queue_id": "A31BEF5F61", "arrival_time": 1796141795, "message_size": 2740, "sender": "shop@example.com",
		            "recipients": ["anna@example.org"]},
		           {"queue_name": "deferred", "queue_id": "EB54AF5F87", "arrival_time": 1796141000, "message_size": 2740, "sender": "shop@example.com",
		            "recipients": ["bo@example.org"]}]
		postcat = ("*** ENVELOPE RECORDS deferred/A/A31BEF5F61 ***\nmessage_size: 2740\n*** MESSAGE CONTENTS deferred/A/A31BEF5F61 ***\n"
		           "Received: from shop\nSubject: =?utf-8?B?VGFrIGZvciBkaW4gb3JkcmU=?=\n =?utf-8?B?IG5yLiAxMjM=?=\nFrom: shop@example.com\n\n"
		           "Subject: not this, it is the body\n*** HEADER EXTRACTED deferred/A/A31BEF5F61 ***\n")

		def call(request, timeout=None):
			if request.full_url.endswith("/get/mailq/all"):
				return Answer(json.dumps(listing).encode())
			if request.full_url.endswith("/get/postcat/A31BEF5F61"):
				return Answer(postcat.encode())
			raise OSError("refused")
		found = mailcow.queue(SETTINGS, opener=call)
		self.assertEqual([item["subject"] for item in found], ["Tak for din ordre nr. 123", ""])

	def test_the_queue_says_whom_each_goes_to_as_mailcow_gives_it(self):
		"""Bug found by the user: mailcow's API gives each recipient as one text, "address (why it waits)", and the
		queue showed none"""
		answer = [{"queue_name": "deferred", "queue_id": "A31BEF5F61", "arrival_time": 1796141795, "message_size": 2740, "sender": "shop@example.com",
		           "recipients": ["anna@example.org (host mx.example.org[192.0.2.9] said: 452 4.2.2 out of storage space (in reply to RCPT TO command))",
		                          "bo@example.org"]}]
		found = mailcow.queue(SETTINGS, opener=opener(answer))
		self.assertEqual([rcpt["address"] for rcpt in found[0]["recipients"]], ["anna@example.org", "bo@example.org"])
		self.assertEqual(found[0]["recipients"][0]["reason"], "host mx.example.org[192.0.2.9] said: 452 4.2.2 out of storage space (in reply to RCPT TO command)")
		self.assertEqual(found[0]["recipients"][1]["reason"], "")
		with self.assertRaises(ValueError):
			mailcow.queue_action(SETTINGS, "super_delete", ["B98C6260CA1"], opener=opener({}))

	def test_the_quarantine(self):
		answer = [{"id": 33, "sender": "x@spam.example", "rcpt": "anna@example.org", "subject": "Win", "score": 14.2, "action": "reject", "virus_flag": 0, "created": 5}]
		found = mailcow.quarantine(SETTINGS, opener=opener(answer))
		self.assertEqual((found[0]["id"], found[0]["recipient"], found[0]["virus"]), ("33", "anna@example.org", False))
		asked = []
		mailcow.quarantine_action(SETTINGS, "release", ["33"], opener=opener({"type": "success"}, asked))
		mailcow.quarantine_action(SETTINGS, "delete", ["33"], opener=opener({"type": "success"}, asked))
		self.assertEqual([body for *_rest, body in asked], [{"items": ["33"], "attr": {"action": "release"}}, ["33"]])

	def test_a_log_newest_first(self):
		answer = [{"time": "10", "program": "postfix/smtpd", "priority": "info", "message": "a"}, {"time": 20, "priority": "warn", "message": "b"}]
		found = mailcow.logs(SETTINGS, "netfilter", 5, opener=opener(answer))
		self.assertEqual([(item["time"], item["program"]) for item in found], [(20, "netfilter"), (10, "postfix/smtpd")])
		with self.assertRaises(ValueError):
			mailcow.logs(SETTINGS, "../etc", opener=opener([]))
		# The watchdog and API logs have no message of their own: one is made of what they have (they showed empty)
		watchdog = mailcow.logs(SETTINGS, "watchdog", opener=opener([{"time": "5", "service": "Postfix", "lvl": "75", "hpnow": "15", "hptotal": "20", "hpdiff": "-1"}]))
		self.assertEqual((watchdog[0]["message"], watchdog[0]["priority"], watchdog[0]["program"]), ("Postfix: 75 % healthy (15 of 20)", "warn", "Postfix"))
		calls = mailcow.logs(SETTINGS, "api", opener=opener([{"time": 6, "uri": "/api/v1/get/status/version", "method": "GET", "remote": "192.0.2.4", "data": ""}]))
		self.assertEqual(calls[0]["message"], "GET /api/v1/get/status/version from 192.0.2.4")

	def test_bans(self):
		answer = {"ban_time": 1800, "max_attempts": 10, "retry_window": 600, "ban_time_increment": True, "whitelist": "192.0.2.0/24\n198.51.100.7",
		          "blacklist": "", "active_bans": [{"network": "203.0.113.9/32", "banned_until": "29m 3s", "queued_for_unban": 0}]}
		found = mailcow.bans(SETTINGS, opener=opener(answer))
		self.assertEqual((found["whitelist"], found["active"][0]["network"]), (["192.0.2.0/24", "198.51.100.7"], "203.0.113.9/32"))
		asked = []
		mailcow.ban_action(SETTINGS, "settings", values={"ban_time": 3600, "whitelist": ["192.0.2.0/24"]}, opener=opener({"type": "success"}, asked))
		self.assertEqual(asked[0][3]["attr"], {"ban_time": 3600, "ban_time_increment": 1, "whitelist": "192.0.2.0/24"})
		for wrong in ({"ban_time": 5}, {"whitelist": ["0.0.0.0/0"]}, {"blacklist": ["not a net"]}):
			with self.assertRaises(ValueError):
				mailcow.ban_action(SETTINGS, "settings", values=wrong, opener=opener({}))

	def test_rate_limits_and_the_spam_filter(self):
		asked = []
		mailcow.set_rate_limit(SETTINGS, "domain", "Example.com", 100, "h", opener=opener({"type": "success"}, asked))
		self.assertEqual(asked[0][3], {"items": ["example.com"], "attr": {"rl_value": 100, "rl_frame": "h"}})
		for args in (("domain", "not a domain", 1, "h"), ("mailbox", "anna@example.com", 5, "w"), ("domain", "example.com", -1, "h")):
			with self.assertRaises(ValueError):
				mailcow.set_rate_limit(SETTINGS, *args, opener=opener({}))
		asked = []
		mailcow.add_spam_rule(SETTINGS, "example.com", "allow", "*@Partner.example.net", opener=opener({"type": "success"}, asked))
		self.assertEqual(asked[0][3], {"domain": "example.com", "object_list": "wl", "object_from": "*@partner.example.net"})
		for sender in ("*", "@", "bad sender!"):
			with self.assertRaises(ValueError):
				mailcow.add_spam_rule(SETTINGS, "example.com", "deny", sender, opener=opener({}))
		self.assertEqual(mailcow.spam_score(SETTINGS, opener=opener({"score": "8,15"})), {"low": 8.0, "high": 15.0})


class RelayTests(unittest.TestCase):
	def test_a_relay_domain_as_mailcow_says_it(self):
		"""mailcow's Relay, Relay All and Relay Non-Local: read as its badges are, and sent as its flags. A relay
		domain's MX stays with its own mail server: only SPF, DMARC and DKIM are wanted"""
		self.assertEqual(mailcow.relay_of({"backupmx": 1, "relay_all_recipients": 1}), "all")
		self.assertEqual(mailcow.relay_of({"backupmx_int": 1, "relay_all_recipients_int": 1, "relay_unknown_only_int": 1}), "nonlocal")
		self.assertEqual(mailcow.relay_of({"backupmx": 1}), "relay")
		self.assertEqual(mailcow.relay_of({"backupmx": 0, "relay_all_recipients": 1}), "")
		self.assertEqual(mailcow.relay_fields("all"), {"backupmx": 1, "relay_all_recipients": 1, "relay_unknown_only": 0})
		self.assertEqual(mailcow.relay_fields(""), {"backupmx": 0, "relay_all_recipients": 0, "relay_unknown_only": 0})
		with self.assertRaises(ValueError):
			mailcow.relay_fields("elsewhere")
		# Relay All has no mailboxes here: its limits are the least mailcow takes, whatever was sent
		self.assertEqual(mailcow.limits_for({"relay": "all", "mailboxes": 10}), {"mailboxes": 0, "aliases": 0, "quota": 1, "maxquota": 1, "defquota": 1})
		self.assertEqual(mailcow.limits_for({"relay": "relay", "mailboxes": 3, "aliases": 5, "quota_mb": 100, "mailbox_quota_mb": 50})["mailboxes"], 3)
		wanted = mailcow.wanted_records("mail.example.com", "shop.dk", {"selector": "dkim", "txt": "v=DKIM1;p=A"}, relay="all")
		self.assertEqual([item["kind"] for item in wanted], ["spf", "dmarc", "dkim"])
		# Its mx is its own mail server: SPF lets this one send by its name, and one there gets it added
		spf = wanted[0]
		self.assertEqual(spf["content"], "v=spf1 a:mail.example.com ~all")
		there = lambda content: {item["kind"]: item["state"] for item in mailcow.check_records(wanted, [{"id": "1", "type": "TXT", "name": "shop.dk", "content": content}])}["spf"]
		self.assertEqual(there('"v=spf1 mx a:mail.example.com -all"'), "ok")
		self.assertEqual(there('"v=spf1 mx include:spf.example.net -all"'), "differs")
		self.assertEqual(mailcow.record_body(spf, {"content": '"v=spf1 mx -all"'})["content"], '"v=spf1 a:mail.example.com mx -all"')


class SetupMailTests(unittest.TestCase):
	def test_the_setup_mailed_to_another_address(self):
		"""What a mailbox's user is sent: webmail at the server's own address, the servers and ports, and its password
		only when it is given"""
		report_spec = importlib.util.spec_from_file_location("site_report_under_test", ROOT_DIR / "lib/site_report.py")
		report = importlib.util.module_from_spec(report_spec)
		report_spec.loader.exec_module(report)
		text = report.mailbox_setup_text("anna@shop.dk", "mail.example.com")
		self.assertIn("Webmail: https://mail.example.com/\n", text)
		self.assertIn("port 993", text)
		self.assertNotIn("Password:", text)
		self.assertIn("sent to you on its own", text)
		with_secret = report.mailbox_setup_html("harbor.example.com", "anna@shop.dk", "mail.example.com", "S3cret<pw>")
		self.assertIn("S3cret&lt;pw&gt;", with_secret)
		self.assertIn('href="https://mail.example.com/"', with_secret)
		self.assertNotIn("SOGo", with_secret)
		# Without the domain's autodiscover and autoconfig records: set up by hand, never said to find the server itself
		by_hand = report.mailbox_setup_text("anna@shop.dk", "mail.example.com", automatic=False)
		self.assertNotIn("finds the server itself", by_hand)
		self.assertIn("by hand", by_hand)
		self.assertIn("by hand", report.mailbox_setup_html("harbor.example.com", "anna@shop.dk", "mail.example.com", automatic=False))


class MailMenuTests(unittest.TestCase):
	def test_a_user_with_mail_reaches_it(self):
		"""A user with Cloudflare and Mail, without Web Server or SQL Server, was sent to Cloudflare from Mail: the menu's
		Mail did nothing. Each part they have is reached; one they do not have leads to the first they have"""
		import subprocess
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		start = source.index("	const wantsSql = location.hash.startsWith")
		block = source[start:source.index("	const hash = decodeURIComponent(location.hash.slice(1));", start)]
		harness = """
const assert = require("node:assert/strict");
const where = (user, hash) => {
	const location = { hash };
	const history = { replaceState: (state, title, to) => { location.hash = to; } };
	const currentUser = user, startView = "sites";
	%s
	return location.hash;
};
const both = { dns: true, mail: true };
assert.equal(where(both, "#mail"), "#mail");
assert.equal(where(both, "#mail/502.dk"), "#mail/502.dk");
assert.equal(where(both, "#dns"), "#dns");
assert.equal(where(both, "#sites"), "#dns");
assert.equal(where({ mail: true }, ""), "#mail");
assert.equal(where({ dns: true }, "#mail"), "#dns");
assert.equal(where({ web: true, mail: true }, "#mail"), "#mail");
assert.equal(where({ sql: true, mail: true }, "#mail"), "#mail");
assert.equal(where({ sql: true }, "#sites"), "#sql");
assert.equal(where({ web: true }, "#sql"), "#sites");
assert.equal(where({ admin: true }, "#mail"), "#mail");
""" % block
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


class ReopenedTests(unittest.TestCase):
	def test_users_of_a_relay_all_domain_get_mailboxes_again(self):
		"""A Relay All domain is given with no mailbox; turned into one that takes mailboxes, its users may have the
		usual number (5), not none. One given a number keeps it"""
		import ast
		import threading
		app = ROOT_DIR / "admin/app.py"
		nodes = [node for node in ast.parse(app.read_text()).body if isinstance(node, ast.FunctionDef) and node.name == "mail_grants_reopened"
		         or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "MAIL_USER_DEFAULT"]
		saved = []
		cfg = {"users": [{"id": "a", "mail_domains": {"schlager.dk": {"mailboxes": 0, "settings": True}}},
		                 {"id": "b", "mail_domains": {"schlager.dk": {"mailboxes": 3}}}, {"id": "c", "mail_domains": {"other.dk": {"mailboxes": 0}}}]}
		ns = {"cfg": cfg, "CONFIG_LOCK": threading.Lock(), "save_config": lambda: saved.append(True), "audit": lambda message: None}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), str(app), "exec"), ns)
		self.assertEqual(ns["mail_grants_reopened"]("schlager.dk"), 1)
		self.assertEqual([user["mail_domains"] for user in cfg["users"]],
		                 [{"schlager.dk": {"mailboxes": 5, "settings": True}}, {"schlager.dk": {"mailboxes": 3}}, {"other.dk": {"mailboxes": 0}}])
		self.assertEqual(saved, [True])


class MailAccessTests(unittest.TestCase):
	def test_a_user_keeps_their_domains_with_a_limit(self):
		user = access.clean({"username": "anna", "role": "user", "mail": True,
		                     "mail_domains": {"Shop.DK": {"mailboxes": 3}, "other.dk": {}, "not a domain": {}}})
		self.assertEqual(user["mail_domains"], {"shop.dk": {"mailboxes": 3}, "other.dk": {}})
		self.assertTrue(access.mail_domain(user, "shop.dk"))
		self.assertFalse(access.mail_domain(user, "third.dk"))
		self.assertEqual(access.mail_limit(user, "shop.dk"), 3)
		self.assertIsNone(access.mail_limit(user, "other.dk"))
		# On with no domain is no access; an administrator keeps every domain, without a limit
		self.assertFalse(access.clean({"username": "bo", "role": "user", "mail": True, "mail_domains": {}})["mail"])
		self.assertTrue(access.mail_domain({"role": "admin"}, "any.dk"))
		self.assertIsNone(access.mail_limit({"role": "admin"}, "any.dk"))
		with self.assertRaises(ValueError):
			access.clean({"username": "c", "role": "user", "mail": True, "mail_domains": {"shop.dk": {"mailboxes": -1}}})
		# Its settings too, where given with the domain
		given = access.clean({"username": "d", "role": "user", "mail": True, "mail_domains": {"shop.dk": {"mailboxes": 2, "settings": True}, "other.dk": {"settings": "yes"}}})
		self.assertEqual(given["mail_domains"], {"shop.dk": {"mailboxes": 2, "settings": True}, "other.dk": {}})
		self.assertTrue(access.mail_settings(given, "shop.dk"))
		# Its settings theirs: the domain's own number of mailboxes holds, not one of theirs
		self.assertIsNone(access.mail_limit(given, "shop.dk"))
		self.assertFalse(access.mail_settings(given, "other.dk"))
		self.assertTrue(access.mail_settings({"role": "admin"}, "any.dk"))


if __name__ == "__main__":
	unittest.main()
