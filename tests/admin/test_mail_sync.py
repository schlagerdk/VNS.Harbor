"""Sync jobs (1.0.222): a mailbox's mail fetched from another IMAP server by mailcow's imapsync, a dry run to start with
that logs in and lists what it would copy; then the real one, run now; the password sent on to mailcow, never read back"""
import importlib.util
import io
import json
from pathlib import Path
import unittest
import urllib.parse

ROOT_DIR = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mailcow_sync_under_test", ROOT_DIR / "lib/mailcow.py")
mailcow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mailcow)

SETTINGS = {"host": "mail.example.com", "key": "ABCDEF-123456-ABCDEF-123456"}
GMAIL = {"id": 1, "name": "Gmail", "host": "imap.gmail.com", "port": 993, "enc": "SSL", "auth_type": "LOGIN", "scope": "all", "active": 1}
JOB = {"id": 7, "user2": "anna@shop.dk", "user1": "anna@gmail.com", "source_id": 1, "source_name": "Gmail", "source_host": "imap.gmail.com",
       "dry": 1, "active": 1, "is_running": 0, "last_run": "2026-12-07 19:00:00", "success": 1, "exit_status": "EX_OK", "mins_interval": 60, "log": "Here is imapsync"}
OTHER = {**JOB, "id": 8, "user2": "bo@other.dk", "log": ""}


class Answer(io.BytesIO):
	def __enter__(self):
		return self

	def __exit__(self, *args):
		return False


class FakeMailcow:
	"""mailcow's API as the Imapsync module answers it: sources and jobs kept, every call noted"""
	def __init__(self):
		self.sources = [dict(GMAIL)]
		self.jobs = [dict(JOB), dict(OTHER)]
		self.asked = []

	def __call__(self, request, timeout=None):
		endpoint = request.full_url.split("/api/v1/", 1)[1]
		body = json.loads(request.data) if request.data else None
		self.asked.append((request.get_method(), endpoint, body))
		if endpoint == "get/syncjob_source/all":
			answer = self.sources
		elif endpoint == "get/syncjobs/all/no_log":
			answer = [{**job, "log": ""} for job in self.jobs]
		elif endpoint.startswith("get/syncjobs/"):
			answer = [job for job in self.jobs if job["user2"] == urllib.parse.unquote(endpoint.rsplit("/", 1)[1])]
		elif endpoint == "add/syncjob_source":
			self.sources.append({"id": 2, "name": body["name"], "host": body["host"], "port": body["port"], "enc": body["enc"], "auth_type": body["auth_type"], "active": 1})
			answer = [{"type": "success", "msg": "imapsync_source_added"}]
		elif endpoint == "add/syncjob":
			self.jobs.append({"id": 9, "user2": body["username"], "user1": body["user1"], "source_id": body["source_id"], "dry": body["dry"], "active": body["active"]})
			answer = [{"type": "success", "msg": "mailbox_modified"}]
		else:
			answer = [{"type": "success", "msg": "ok"}]
		return Answer(json.dumps(answer).encode())


class SyncTests(unittest.TestCase):
	def setUp(self):
		self.fake = FakeMailcow()

	def test_a_domains_jobs_alone(self):
		jobs = mailcow.sync_jobs(SETTINGS, "shop.dk", opener=self.fake)
		self.assertEqual([job["id"] for job in jobs], [7])
		self.assertEqual({key: jobs[0][key] for key in ("mailbox", "user1", "source_host", "dry", "active", "running", "success")},
		                 {"mailbox": "anna@shop.dk", "user1": "anna@gmail.com", "source_host": "imap.gmail.com", "dry": 1, "active": 1, "running": 0, "success": 1})
		self.assertNotIn("log", jobs[0])

	def test_a_job_with_its_log_and_only_its_mailboxs(self):
		self.assertEqual(mailcow.sync_job(SETTINGS, "anna@shop.dk", 7, opener=self.fake)["log"], "Here is imapsync")
		with self.assertRaises(ValueError):
			mailcow.sync_job(SETTINGS, "anna@shop.dk", 8, opener=self.fake)

	def test_a_new_job_is_a_dry_run_on_the_chosen_source(self):
		made = mailcow.add_sync_job(SETTINGS, "anna@shop.dk", {"source_id": 1, "user1": "anna@gmail.com", "password1": "app pass"}, opener=self.fake)
		self.assertEqual(made, 9)
		body = next(body for method, endpoint, body in self.fake.asked if endpoint == "add/syncjob")
		self.assertEqual((body["username"], body["source_id"], body["user1"], body["password1"], body["dry"], body["active"]), ("anna@shop.dk", 1, "anna@gmail.com", "app pass", 1, 1))
		# Spam, junk and Gmail's labels that hold every message again left out, to start with
		self.assertEqual(body["exclude"], "(?i)spam|(?i)junk|(?i)All.Mail|(?i)Important|(?i)Starred")
		self.assertEqual((body["delete1"], body["delete2"]), (0, 0), "nothing deleted on either side")
		# Asked for the real one at once: a dry run all the same
		mailcow.add_sync_job(SETTINGS, "anna@shop.dk", {"source_id": 1, "user1": "anna@gmail.com", "password1": "x", "dry": False}, opener=self.fake)
		self.assertEqual([body["dry"] for _, endpoint, body in self.fake.asked if endpoint == "add/syncjob"], [1, 1])
		with self.assertRaises(ValueError):
			mailcow.add_sync_job(SETTINGS, "anna@shop.dk", {"source_id": 5, "user1": "a", "password1": "b"}, opener=self.fake)
		with self.assertRaises(ValueError):
			mailcow.add_sync_job(SETTINGS, "anna@shop.dk", {"source_id": 1, "user1": "a", "password1": ""}, opener=self.fake)

	def test_the_folders_left_out_are_its_own(self):
		self.assertEqual(mailcow.sync_exclude({"exclude": "(?i)trash|Old/2020"}), r"(?i)trash|Old\/2020", "a / escaped for mailcow")
		self.assertEqual(mailcow.sync_exclude({"exclude": r"Old\/2020"}), r"Old\/2020", "one escaped already left as it is")
		self.assertEqual(mailcow.sync_exclude({}), mailcow.SYNC_EXCLUDE)
		with self.assertRaises(ValueError):
			mailcow.sync_exclude({"exclude": "a\nb"})
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		self.assertIn('const MAIL_SYNC_EXCLUDE = "' + mailcow.SYNC_EXCLUDE + '";', source, "the page starts from the same")

	def test_a_source_is_made_once(self):
		self.assertEqual(mailcow.add_sync_source(SETTINGS, {"host": "imap.gmail.com", "port": 993, "enc": "SSL"}, opener=self.fake), 1)
		self.assertFalse(any(endpoint == "add/syncjob_source" for _, endpoint, _ in self.fake.asked))
		self.assertEqual(mailcow.add_sync_source(SETTINGS, {"host": "IMAP.Example.com", "port": 143, "enc": "TLS"}, opener=self.fake), 2)
		body = next(body for _, endpoint, body in self.fake.asked if endpoint == "add/syncjob_source")
		self.assertEqual((body["host"], body["port"], body["enc"], body["scope"]), ("imap.example.com", 143, "TLS", "all"))
		self.assertEqual(body["name"], "imap.example.com", "the server's name where none is given")
		mailcow.add_sync_source(SETTINGS, {"name": "Old office", "host": "mail.example.org", "port": 993, "enc": "SSL"}, opener=self.fake)
		self.assertEqual([body["name"] for _, endpoint, body in self.fake.asked if endpoint == "add/syncjob_source"][-1], "Old office")
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		self.assertIn('el("label", {}, "Name", sourceName)', source)
		for bad in ({"host": "not a host"}, {"host": "imap.example.com", "enc": "SSH"}, {"host": "imap.example.com", "port": 70000}):
			with self.assertRaises(ValueError):
				mailcow.add_sync_source(SETTINGS, bad, opener=self.fake)

	def test_start_sync_runs_it_now(self):
		mailcow.edit_sync_job(SETTINGS, 7, {"dry": False, "active": True, "run": True}, opener=self.fake)
		edit = next(body for _, endpoint, body in self.fake.asked if endpoint == "edit/syncjob")
		self.assertEqual(edit["items"], ["7"])
		self.assertEqual(edit["attr"]["dry"], 0)
		self.assertEqual(edit["attr"]["active"], 1)
		self.assertIn("last_run", edit["attr"], "its last run forgotten, so the runner takes it at once")
		self.assertNotIn("password1", edit["attr"], "no password: mailcow keeps its own")
		self.assertTrue(any(endpoint == "edit/syncjob/run_next" for _, endpoint, _ in self.fake.asked))
		with self.assertRaises(ValueError):
			mailcow.edit_sync_job(SETTINGS, 7, {}, opener=self.fake)

	def test_edited(self):
		"""Edit… (1.0.223): its login, the folders left out and how often, its password kept where none is typed"""
		self.assertEqual(mailcow.sync_jobs(SETTINGS, "shop.dk", opener=self.fake)[0]["exclude"], "")
		mailcow.edit_sync_job(SETTINGS, 7, {"user1": "anna@gmail.com", "exclude": "(?i)spam|Old/2020", "mins_interval": 30}, opener=self.fake)
		edit = next(body for _, endpoint, body in self.fake.asked if endpoint == "edit/syncjob")
		self.assertEqual(edit["attr"], {"user1": "anna@gmail.com", "exclude": r"(?i)spam|Old\/2020", "mins_interval": 30})
		source = (ROOT_DIR / "admin/static/app.js").read_text()
		self.assertIn('keep(tonedButton("Edit…", "pencil", "gray", () => editMailSync(job, again)))', source)
		self.assertIn("textContent: `Leaves out ${job.exclude}`", source)

	def test_progress_from_the_dry_runs_log(self):
		"""How far a running job is (1.0.223), about: the mailbox's messages gained against what the dry run would have
		copied, read from its log as imapsync writes it (a real dry run's lines)"""
		log = ("Host2: folder [INBOX] has 0 messages mentioned by SELECT\n"
		       "Host1: folder [INBOX] has 7918 messages in total (mentioned by SELECT)\n"
		       "Host2: folder [INBOX] has 40 messages in total (mentioned by SELECT)\n"
		       "Host2: folder [Trash] has 2 messages in total (mentioned by SELECT)\n"
		       "Host2: folder [INBOX] has 40 messages in total (mentioned by SELECT)\n"
		       "Messages transferred                    : 0 \t(could be 10821 without --dry mode)\n"
		       "Messages found in host1 not in host2    : 10640 messages\n")
		totals = mailcow.sync_totals(log)
		self.assertEqual(totals, {"total": 10821, "before": 42})
		progress = mailcow.sync_progress(totals, {"messages": 5452, "used_mb": 500})
		self.assertEqual((progress["done"], progress["total"], progress["percent"]), (5410, 10821, 50))
		# A real run's log (no --dry): the messages not here yet
		self.assertEqual(mailcow.sync_totals("Messages transferred : 5\nMessages found in host1 not in host2    : 7 messages\n"), {"total": 7, "before": 0})
		# No log to go by: what the mailbox has so far, alone
		self.assertIsNone(mailcow.sync_totals(""))
		self.assertEqual(mailcow.sync_progress(None, {"messages": 12, "used_mb": 3}), {"messages_now": 12, "mb_now": 3})
		# Never past all of it
		self.assertEqual(mailcow.sync_progress(totals, {"messages": 90000})["percent"], 100)

	def test_deleted(self):
		mailcow.delete_sync_job(SETTINGS, 7, opener=self.fake)
		self.assertEqual(self.fake.asked[-1][1:], ("delete/syncjob", ["7"]))


class PageTests(unittest.TestCase):
	source = (ROOT_DIR / "admin/static/app.js").read_text()

	def test_a_dry_run_first_and_start_sync_after_it_went_well(self):
		new = self.source[self.source.index("function newMailSync("):]
		new = new[:new.index("\n}\n")]
		self.assertNotIn("Sync at once", new, "always a dry run first")
		self.assertIn('ok: "Start dry run"', new)
		self.assertNotIn("wide: true", new)
		self.assertIn("const ready = job.dry && job.success && !job.running;", self.source)
		self.assertIn('...(ready ? [keep(tonedButton("Start sync…"', self.source)

	def test_no_service_offered_of_harbors_own(self):
		"""The servers to fetch from (1.0.223): mailcow's sources and one typed in, no Gmail of Harbor's own, which a
		mailcow set up from the bottom does not have"""
		new = self.source[self.source.index("function newMailSync("):]
		new = new[:new.index("\n}\n")]
		self.assertNotIn('value: "gmail"', new)
		self.assertIn('value: "other"', new)

	def test_no_run_now_while_it_waits(self):
		"""Waiting (1.0.223): it runs within a minute already, so no Run now; read again by itself until it has run"""
		self.assertIn("const runNow = job.active && !job.running && job.success !== null ?", self.source)
		self.assertIn("if (found.jobs.some((job) => job.active && (job.running || job.success === null))) {", self.source)

	def test_microsoft_365_typed_in_stops_at_mailcow(self):
		"""Microsoft 365 typed in (1.0.224): it takes no password for IMAP, only OAuth, so no job is made here: its login
		and Start dry run hidden, and mailcow opened to make its source with OAuth"""
		new = self.source[self.source.index("function newMailSync("):]
		new = new[:new.index("\n}\n")]
		self.assertIn("const microsoft = server.value === \"other\" && /(^|\\.)(office365|outlook)\\.com$/.test(chosen);", new)
		# The dialog itself (#dlg-form), not its form (#form-dialog), which has no open: the button was left shown
		self.assertIn("if (formDialog.open) ok.hidden = microsoft;", new)
		self.assertIn("login.hidden = microsoft;", new)
		self.assertIn("port.disabled = microsoft;", new)
		self.assertIn("encChoice.hidden = microsoft;", new)
		# A server chosen: its name next where it is typed in, else the login there
		self.assertIn('(server.value === "other" ? sourceName : user).focus();', new)
		self.assertIn('tonedButton("Open mailcow", "external", "blue"', new)
		self.assertTrue(new.rstrip().endswith("showServer();"), "shown as the dialog opens, its button with it")

	def test_an_oauth_source_takes_no_password(self):
		fake = FakeMailcow()
		fake.sources.append({"id": 3, "name": "MS 365", "host": "outlook.office365.com", "port": 993, "enc": "SSL", "auth_type": "XOAUTH2", "active": 1})
		mailcow.add_sync_job(SETTINGS, "anna@shop.dk", {"source_id": 3, "user1": "anna@shop.onmicrosoft.com"}, opener=fake)
		body = next(body for _, endpoint, body in fake.asked if endpoint == "add/syncjob")
		self.assertNotIn("password1", body)

	def test_only_where_mail_is_kept_here(self):
		self.assertIn('const sync = ["", "nonlocal"].includes(domain.relay) && mailboxes.length ?', self.source)

	def test_the_route_never_returns_the_password(self):
		app = (ROOT_DIR / "admin/app.py").read_text()
		route = app[app.index("def api_mail_sync_job("):]
		route = route[:route.index("\n\n\n")]
		self.assertNotIn("password1", route)


if __name__ == "__main__":
	unittest.main()
