"""A site's last day (Expiry on its page, harbor/sites/expiry.py): the page in its Apache configs, the deletion, what a
lock stops, what is kept, and who is told"""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from harbor.cli import main
from harbor.core.system import RecordingSystem, Result, Stop
from harbor.sites import expiry

CONFIG = """<VirtualHost *:80>
  ServerName {name}
  Redirect permanent / https://{name}/
</VirtualHost>

<VirtualHost *:443>
  ServerName {name}
  RewriteEngine On
  RewriteRule /(.*) ws://127.0.0.1:5000/$1 [P,L]
  ProxyPass / http://127.0.0.1:5000/
</VirtualHost>
"""
TODAY = date.today()


def day(offset):
	return (TODAY + timedelta(days=offset)).isoformat()


class ExpiryTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		for path in ("etc/apache2/sites-available", "etc/apache2/sites-enabled", "etc/systemd/system", "etc/cron.d", "var/www/shop.example.com",
		             "var/www/admin.example.com/app", "var/lib/harbor/sites", "var/lib/vns-roots"):
			(self.root / path).mkdir(parents=True)
		self.config = self.root / "etc/apache2/sites-available/shop.example.com.conf"
		self.config.write_text(CONFIG.format(name="shop.example.com"))
		self.entry = self.root / "var/lib/harbor/sites/shop.example.com/expiry.json"
		(self.root / "var/www/admin.example.com/app/audit.log").write_text("")
		self.system = RecordingSystem(root=self.root)
		self.mails = []
		sent = mock.patch.object(expiry, "tell", side_effect=lambda system, name, entry, what, **_: self.mails.append(what))
		sent.start()
		self.addCleanup(sent.stop)

	def kept(self):
		return json.loads(self.entry.read_text())

	def set(self, offset, then="page", **more):
		"""As it was set some days ago: the job is what is tried"""
		self.entry.parent.mkdir(parents=True, exist_ok=True)
		self.entry.write_text(json.dumps({"last_day": day(offset), "then": then, "told": [], **more}))

	def test_the_page_comes_before_what_sends_a_visitor_on_and_goes_away_whole(self):
		before = self.config.read_text()
		text = expiry.with_page(before)
		self.assertEqual(text.count("RewriteRule ^ - [G]"), 2, "on HTTP and HTTPS")
		self.assertLess(text.rindex("RewriteRule ^ - [G]"), text.index("ws://"))
		self.assertIn(r"!^/\.well-known/acme-challenge/", text)
		self.assertEqual(expiry.with_page(text), text, "once")
		self.assertEqual(expiry.without_page(text), before)

	def test_nothing_on_the_last_day_and_the_page_from_the_day_after(self):
		self.set(0)
		self.assertEqual(expiry.run(self.system), 0)
		self.assertNotIn(expiry.START, self.config.read_text())
		self.set(-1)
		self.assertEqual(expiry.run(self.system), 0)
		self.assertIn(expiry.START, self.config.read_text())
		self.assertTrue((self.root / "var/lib/vns/offline/expired.html").is_file())
		self.assertTrue((self.root / "var/www/shop.example.com").is_dir(), "nothing deleted")
		self.assertEqual(self.mails[-1], "expired")

	def test_moving_or_removing_the_date_brings_the_site_back(self):
		before = self.config.read_text()
		for bring_back in (lambda: expiry.save(self.system, "shop.example.com", day(30), "page"), lambda: expiry.clear(self.system, "shop.example.com")):
			self.set(-1)
			expiry.run(self.system)
			self.assertIn(expiry.START, self.config.read_text())
			bring_back()
			self.assertEqual(self.config.read_text(), before)
		self.assertFalse(self.entry.exists())

	def test_deleted_from_the_day_after_never_before(self):
		self.set(0, "delete")
		expiry.run(self.system)
		self.assertTrue((self.root / "var/www/shop.example.com").is_dir())
		self.set(-1, "delete")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertFalse((self.root / "var/www/shop.example.com").exists())
		self.assertFalse(self.config.exists())
		self.assertFalse(self.entry.exists(), "a new site of the same name is not deleted by it")
		self.assertEqual(json.loads((self.root / "var/lib/harbor/expired-sites.json").read_text()), ["shop.example.com"])
		self.assertIn("Deleted shop.example.com", (self.root / "var/www/admin.example.com/app/audit.log").read_text())
		self.assertEqual(self.mails[-1], "deleted")

	def test_a_locked_sites_date_works_as_on_any_site(self):
		"""Once a locked site has a last day, it works as on an unlocked one: the lock held what the date does back
		until it was unlocked (1.6.52)"""
		for lock in ("locked.json", "locked.prod.json"):
			self.set(-1, "page")
			(self.entry.parent / lock).write_text("{}")
			self.assertEqual(expiry.run(self.system), 0)
			self.assertIn(expiry.START, self.config.read_text())
			self.assertNotIn("error", self.kept())
			expiry.clear(self.system, "shop.example.com")
			self.assertNotIn(expiry.START, self.config.read_text())
			(self.entry.parent / lock).unlink()
		self.set(-1, "delete")
		(self.entry.parent / "locked.json").write_text("{}")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertFalse((self.root / "var/www/shop.example.com").exists())

	def test_a_locked_sites_date_is_changed_and_a_new_one_not_set(self):
		"""Expiry… was gone from a locked site, and changing its date meant unlocking it: a date it has is changed and
		taken away on it too, with its page. A new one is not set while it is locked (1.6.52)"""
		before = self.config.read_text()
		(self.entry.parent).mkdir(parents=True, exist_ok=True)
		(self.entry.parent / "locked.json").write_text("{}")
		with self.assertRaises(Stop):
			expiry.save(self.system, "shop.example.com", day(9), "page")
		self.set(20)
		expiry.save(self.system, "shop.example.com", day(9), "page", note="Send them their data")
		self.assertEqual(self.kept()["last_day"], day(9))
		self.set(-1)
		expiry.run(self.system)
		self.assertIn(expiry.START, self.config.read_text())
		# Moved on: its page goes at once, locked or not
		expiry.save(self.system, "shop.example.com", day(30), "page")
		self.assertEqual(self.config.read_text(), before)
		expiry.clear(self.system, "shop.example.com")
		self.assertFalse(self.entry.exists())

	def test_one_that_could_not_be_deleted_shows_the_page_and_is_tried_again(self):
		self.set(-1, "delete")
		with mock.patch("harbor.sites.delete.delete_site", side_effect=Stop("its server did not answer")):
			self.assertEqual(expiry.run(self.system), 1)
		self.assertIn(expiry.START, self.config.read_text())
		self.assertIn("its server did not answer", self.kept()["error"])
		self.assertEqual(self.mails[-1], "failed")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertFalse((self.root / "var/www/shop.example.com").exists())

	def test_a_date_typed_wrong_deletes_nothing(self):
		for last_day in (day(-1), "", "2027-13-40", "14.01.2027"):
			with self.assertRaises(Stop):
				expiry.save(self.system, "shop.example.com", last_day, "delete")
		for last_day in (day(-2), "", "2027-13-40", "14.01.2027"):
			with self.assertRaises(Stop):
				expiry.save(self.system, "shop.example.com", last_day, "page")
		self.assertFalse(self.entry.exists())
		# One past already stays while its note is changed, but is not made a deletion
		self.set(-1)
		expiry.save(self.system, "shop.example.com", day(-1), "page", note="Send the data")
		self.assertEqual(self.kept()["note"], "Send the data")
		for wrong in ((day(-1), "delete"), (day(-2), "page")):
			with self.assertRaises(Stop):
				expiry.save(self.system, "shop.example.com", *wrong)
		self.set(-1, "delete")
		self.entry.write_text(self.entry.read_text().replace(day(-1), "soon"))
		expiry.run(self.system)
		self.assertTrue((self.root / "var/www/shop.example.com").is_dir(), "a date that cannot be read")

	def test_now_is_yesterday_done_at_once_and_never_a_deletion(self):
		"""Now in the dialog: expired from the moment it is saved, its page at once and nobody mailed of it (1.6.52)"""
		expiry.save(self.system, "shop.example.com", day(-1), "page")
		self.assertIn(expiry.START, self.config.read_text())
		self.assertTrue(self.kept()["shown"])
		self.assertEqual(expiry.run(self.system), 0)
		self.assertEqual(self.mails, [])
		expiry.clear(self.system, "shop.example.com")
		self.assertNotIn(expiry.START, self.config.read_text())
		with self.assertRaises(Stop):
			expiry.save(self.system, "shop.example.com", day(-1), "delete")

	def test_a_site_put_back_after_its_deletion_is_not_deleted_again(self):
		self.set(-1, "delete")
		expiry.restored(self.system, "shop.example.com")
		expiry.run(self.system)
		self.assertTrue((self.root / "var/www/shop.example.com").is_dir())
		self.assertIn(expiry.START, self.config.read_text())

	def test_a_site_only_stopped_or_only_reminded_of_shows_no_message(self):
		(self.root / "etc/systemd/system/shop.example.com.service").write_text("[Service]\n")
		mark = self.root / "var/lib/harbor/expiry-stopped/shop.example.com"
		before, ran = self.config.read_text(), self.system.commands
		self.set(-1, "stop")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertIn("systemctl stop shop.example.com", ran)
		self.assertEqual((self.config.read_text(), mark.is_file()), (before, True))
		self.assertEqual(self.mails[-1], "expired")
		# With the message instead, and back again
		expiry.save(self.system, "shop.example.com", day(-1), "page")
		self.assertIn(expiry.START, self.config.read_text())
		self.assertFalse(mark.exists())
		expiry.save(self.system, "shop.example.com", day(-1), "stop")
		self.assertEqual((self.config.read_text(), mark.is_file()), (before, True))
		# Only reminded of: up again, and left so
		ran.clear()
		expiry.save(self.system, "shop.example.com", day(-1), "remind")
		self.assertIn("systemctl start shop.example.com", ran)
		ran.clear()
		self.assertEqual(expiry.run(self.system), 0)
		self.assertEqual((ran, self.config.read_text(), mark.exists()), ([], before, False))

	def test_the_site_is_stopped_and_started_again_when_it_is_not_to_be(self):
		(self.root / "etc/systemd/system/shop.example.com.service").write_text("[Service]\n")
		mark = self.root / "var/lib/harbor/expiry-stopped/shop.example.com"
		ran = self.system.commands
		self.set(-1)
		expiry.save(self.system, "shop.example.com", day(-1), "stop")
		self.assertNotIn(expiry.START, self.config.read_text())
		self.assertEqual(mark.read_text(), "enabled\n")
		self.assertIn("systemctl stop shop.example.com", ran)
		# The message instead: started, once
		ran.clear()
		expiry.save(self.system, "shop.example.com", day(-1), "page")
		self.assertIn("systemctl enable shop.example.com", ran)
		self.assertIn("systemctl start shop.example.com", ran)
		self.assertIn(expiry.START, self.config.read_text())
		self.assertFalse(mark.exists())
		# One stopped by hand is not started later
		self.system.answers["systemctl is-active --quiet shop.example.com"] = Result(3, "", "")
		ran.clear()
		expiry.save(self.system, "shop.example.com", day(-1), "stop")
		expiry.clear(self.system, "shop.example.com")
		self.assertNotIn("systemctl start shop.example.com", ran)
		# Static files have no service: nothing to stop
		self.system.answers.clear()
		(self.root / "etc/systemd/system/shop.example.com.service").unlink()
		self.set(-1)
		expiry.save(self.system, "shop.example.com", day(-1), "stop")
		self.assertNotIn("systemctl stop shop.example.com", ran)

	def test_on_windows_it_is_never_stopped_or_deleted(self):
		(self.root / "var/lib/harbor/servers.json").write_text(json.dumps({"iis": {"kind": "windows", "share": "x"}, "linux": {"host": "x"}}))
		name = "windows:iis/Old Shop"
		for wrong in ((name, "stop"), (name, "delete"), ("windows:other/Shop", "remind"), ("windows:linux/Shop", "remind"), ("windows:iis/../x", "remind"), ("windows:iis/", "remind")):
			with self.assertRaises(Stop, msg=wrong):
				expiry.save(self.system, wrong[0], day(5), wrong[1])
		with mock.patch.object(expiry, "environment_ids", return_value=["iis"]), mock.patch.object(expiry, "places", return_value=[("iis", "x", "windows")]):
			with self.assertRaises(Stop):
				expiry.save(self.system, "shop.example.com", day(5), "delete", env="iis")
			expiry.save(self.system, "shop.example.com", day(5), "remind", env="iis")
			expiry.clear(self.system, "shop.example.com", "iis")
		expiry.save(self.system, name, day(20), "remind", note="Remember to delete it from the Windows server")
		self.assertEqual(expiry.windows_refs(self.system), [name])
		self.assertEqual(expiry.run(self.system), 0)
		self.assertEqual(self.mails, [])
		expiry.run(self.system, today=TODAY + timedelta(days=10))
		self.assertEqual(self.mails, [], "nothing before its last day")
		expiry.run(self.system, today=TODAY + timedelta(days=20))
		self.assertEqual(self.mails[-1], "today")
		expiry.clear(self.system, name)
		self.assertEqual(expiry.windows_refs(self.system), [])
		# Its server taken off Servers: its date goes with it
		expiry.save(self.system, name, day(20), "remind")
		(self.root / "var/lib/harbor/servers.json").write_text("{}")
		expiry.run(self.system)
		self.assertEqual(expiry.windows_refs(self.system), [])

	def test_on_windows_the_message_is_app_offline(self):
		"""Windows sites were only reminded of: IIS shows app_offline.htm in place of a .NET app (1.6.52)"""
		(self.root / "var/lib/harbor/servers.json").write_text(json.dumps({"iis": {"kind": "windows", "share": "x"}}))
		name = "windows:iis/Old Shop"
		shown = []
		share = mock.Mock(expired_page=lambda text: shown.append(text) or bool(text))
		with mock.patch.object(expiry, "windows_share", return_value=share) as opened:
			expiry.save(self.system, name, day(20), "page")
			self.assertEqual(shown, [], "nothing before its last day")
			expiry.run(self.system, today=TODAY + timedelta(days=21))
			self.assertIn("This website has expired", shown[-1])
			self.assertTrue(expiry.read(self.system, name)["shown"])
			self.assertEqual(opened.call_args.args[1], name)
			expiry.clear(self.system, name)
			self.assertEqual(shown[-1], "")
			# An environment on Windows: the message, never stopped
			with mock.patch.object(expiry, "environment_ids", return_value=["iis"]), mock.patch.object(expiry, "places", return_value=[("iis", "x", "windows")]):
				self.own(self.entry.with_name("expiry.iis.json"), -1)
				expiry.run(self.system)
				self.assertEqual(opened.call_args.args[1:], ("shop.example.com", "iis"))
				self.assertIn("This website has expired", shown[-1])
				expiry.clear(self.system, "shop.example.com", "iis")
				self.assertEqual(shown[-1], "")
				self.assertEqual(expiry.pages(self.system, "shop.example.com", True, "iis", stop=True), [])
				self.assertEqual(shown[-1], "")

	def test_databases_go_by_the_connection_as_it_is_now_and_shared_ones_stay(self):
		connection = {"id": "one", "name": "SQL", "host": "sql.example.com", "port": 1433, "username": "sa", "password": "secret",
		              "backup_directory": "/b", "trust_certificate": True}
		(self.root / "var/www/admin.example.com/app/sql-connections.json").write_text(json.dumps([connection]))
		(self.root / "var/lib/vns-roots/other.example.com").mkdir()
		wanted = [{"engine": "mssql", "database": name, "connection": identifier, "host": "sql.example.com"}
		          for name, identifier in (("shop", "one"), ("Shared", "one"), ("gone", "two"))]
		with mock.patch("harbor.sites.convert.describe", return_value={"unit": "other.example.com", "engine": "mssql", "database": "shared"}):
			found, kept = expiry.chosen_databases(self.system, "shop.example.com", {"databases": wanted})
		self.assertEqual([item["database"] for item in found], ["shop"])
		self.assertEqual(found[0]["connection"]["password"], "secret")
		self.assertEqual(len(kept), 2)

	def test_an_environment_on_another_server_gets_the_page_from_its_own_harbor(self):
		where = mock.Mock(IP="192.0.2.5")
		self.set(-1)
		with mock.patch.object(expiry, "places", return_value=[("main", "shop.example.com", ""), ("prod", "www.example.com", where), ("iis", "x", "windows")]), \
				mock.patch("harbor.sites.convert._remote_run", return_value=Result(1, "", "invalid choice: 'expired-page'")) as asked, \
				mock.patch.object(expiry, "windows_page"):
			self.assertEqual(expiry.run(self.system), 1)
			self.assertEqual(asked.call_args.args[2], ("site", "expired-page", "www.example.com"))
			self.assertIn("192.0.2.5", self.kept()["error"])
			asked.return_value = Result(0, "", "")
			self.assertEqual(expiry.run(self.system), 0)
			self.assertNotIn("error", self.kept())
			expiry.clear(self.system, "shop.example.com")
			self.assertEqual(asked.call_args.args[2], ("site", "expired-page", "www.example.com", "--off"))

	def environment(self, target, unit):
		"""An environment in a folder of the site's, here"""
		folder = self.root / "var/www/shop.example.com" / f"_{target}"
		folder.mkdir()
		script = self.root / f"var/www/shop.example.com/scripts/targets/{target}/publish_prod.sh"
		script.parent.mkdir(parents=True)
		script.write_text(f"PROD_LOCAL_PATH='/var/www/shop.example.com/_{target}'\nPROD_FOLDER='{unit}'\nPROD_BINDING='{unit}'\n")
		config = self.root / f"etc/apache2/sites-available/{unit}.conf"
		config.write_text(CONFIG.format(name=unit))
		return folder, config, self.entry.with_name(f"expiry.{target}.json")

	def own(self, path, offset, then="page"):
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(json.dumps({"last_day": day(offset), "then": then, "told": []}))

	def test_one_environment_alone_expires(self):
		folder, config, entry = self.environment("staging", "staging.example.com")
		_, other, _ = self.environment("test", "test.example.com")
		self.own(entry, -1)
		self.assertEqual(expiry.run(self.system), 0)
		self.assertIn(expiry.START, config.read_text())
		for path in (self.config, other):
			self.assertNotIn(expiry.START, path.read_text())
		self.own(entry, -1, "delete")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertFalse(folder.exists() or config.exists() or entry.exists())
		self.assertTrue(self.config.exists() and other.exists(), "the rest goes on")
		self.assertFalse((self.root / "var/lib/harbor/expired-sites.json").exists(), "the site is still its maker's")

	def test_the_site_and_an_environment_each_keep_their_own_page(self):
		_, config, entry = self.environment("staging", "staging.example.com")
		self.set(-1)
		self.own(entry, -1)
		expiry.run(self.system)
		expiry.clear(self.system, "shop.example.com")
		self.assertNotIn(expiry.START, self.config.read_text())
		self.assertIn(expiry.START, config.read_text(), "its own day has passed all the same")
		self.set(-1)
		expiry.run(self.system)
		expiry.clear(self.system, "shop.example.com", "staging")
		self.assertIn(expiry.START, config.read_text(), "the site's has")
		expiry.clear(self.system, "shop.example.com")
		self.assertNotIn(expiry.START, config.read_text())

	def test_a_locked_environment_is_deleted_on_its_own_last_day(self):
		folder, _, entry = self.environment("staging", "staging.example.com")
		self.own(entry, -1, "delete")
		(entry.parent / "locked.staging.json").write_text("{}")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertFalse(folder.exists())

	def test_an_environment_that_is_not_there(self):
		with self.assertRaises(Stop):
			expiry.save(self.system, "shop.example.com", day(5), "delete", env="staging")
		gone = self.entry.with_name("expiry.staging.json")
		self.own(gone, -1, "delete")
		self.assertEqual(expiry.run(self.system), 0)
		self.assertFalse(gone.exists())
		self.assertTrue((self.root / "var/www/shop.example.com").is_dir())

	def test_an_environments_database_the_main_site_uses_is_kept(self):
		self.environment("staging", "staging.example.com")
		(self.root / "var/lib/vns-roots/shop.example.com").mkdir()
		wanted = {"databases": [{"engine": "mssql", "database": "shop", "connection": "one", "host": "sql.example.com"}]}
		with mock.patch("harbor.sites.convert.describe", return_value={"unit": "shop.example.com", "engine": "mssql", "database": "shop"}):
			self.assertEqual(expiry.chosen_databases(self.system, "shop.example.com", wanted, "staging"), ([], ["shop (shop.example.com uses it too)"]))

	def test_a_config_apache_refuses_is_taken_back(self):
		before = self.config.read_text()
		with mock.patch.object(self.system, "run", side_effect=lambda *argv, **_: Result(1 if argv[0] == "apache2ctl" else 0, "", "")):
			with self.assertRaises(Stop):
				expiry.page(self.system, "shop.example.com")
		self.assertEqual(self.config.read_text(), before)

	def test_the_commands_and_the_job(self):
		self.assertEqual(main(["site", "expiry", "shop.example.com", "--last-day", day(40), "--then", "delete", "--by=martin"], self.system), 0)
		self.assertEqual((self.kept()["then"], self.kept()["by"]), ("delete", "martin"))
		self.assertEqual(main(["server", "expiry", "run", "--dry-run"], self.system), 0)
		self.assertEqual(main(["site", "expiry", "shop.example.com", "--off"], self.system), 0)
		self.assertFalse(self.entry.exists())
		self.assertEqual(main(["server", "expiry", "install"], self.system), 0)
		self.assertIn("server expiry run", (self.root / "etc/cron.d/vns-expiry").read_text())
		source = Path(__file__).resolve().parents[1]
		for file in ("harbor/install/update.py", "harbor/server/init.py"):
			self.assertIn('"expiry", "install"', (source / file).read_text())


class MailTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		(self.root / "etc/harbor/secrets").mkdir(parents=True)
		(self.root / "etc/harbor/secrets/mail.json").write_text(json.dumps({"host": "mail.example.com", "port": 25, "sender": "harbor@example.com", "to": ["me@example.com"]}))
		(self.root / "var/www/shop.example.com").mkdir(parents=True)
		self.system = RecordingSystem(root=self.root)
		self.sent = []
		report = expiry.helper("site_report")
		self.works = True

		def send(settings, to, subject, body, html=None):
			if not self.works:
				raise OSError("no answer")
			self.sent.append(subject)
			self.to, self.body, self.html = to, body, html
		report.send = send
		patched = mock.patch.object(expiry, "helper", return_value=report)
		patched.start()
		self.addCleanup(patched.stop)

	def test_each_thing_is_mailed_once_and_again_when_it_could_not_be_sent(self):
		expiry.save(self.system, "shop.example.com", day(20), "delete")
		expiry.run(self.system)
		self.assertEqual(self.sent, [], "20 days before")
		self.works = False
		expiry.run(self.system, today=TODAY + timedelta(days=6))
		self.works = True
		for ahead in (6, 7, 19, 19, 20):
			expiry.run(self.system, today=TODAY + timedelta(days=ahead))
		self.assertEqual(len(self.sent), 2, self.sent)
		self.assertIn("is deleted on", self.sent[0])
		self.assertIn("is deleted on", self.sent[1])

	def test_site_expiry_under_notifications_says_who_and_when(self):
		self.assertEqual(expiry.alerts(self.system), {"enabled": True, "emails": [], "days": 14})
		for wrong in ({"emails": ["no address"]}, {"days": 1}, {"days": True}, {"enabled": "y"}, {"other": 1}, []):
			with self.assertRaises(ValueError):
				expiry.save_alerts(self.system, wrong)
		expiry.save_alerts(self.system, {"enabled": True, "emails": ["ops@example.com"], "days": 30})
		expiry.save(self.system, "shop.example.com", day(40), "delete")
		expiry.run(self.system, today=TODAY + timedelta(days=9))
		self.assertEqual(self.sent, [])
		expiry.run(self.system, today=TODAY + timedelta(days=10))
		self.assertEqual((len(self.sent), self.to), (1, ["ops@example.com"]))
		# Off, nothing is mailed, nor later for what happened meanwhile
		expiry.save_alerts(self.system, {"enabled": False, "emails": ["ops@example.com"], "days": 7})
		expiry.save(self.system, "shop.example.com", day(40), "delete")
		expiry.run(self.system, today=TODAY + timedelta(days=35))
		expiry.save_alerts(self.system, {"enabled": True, "emails": [], "days": 7})
		expiry.run(self.system, today=TODAY + timedelta(days=35))
		self.assertEqual(len(self.sent), 1)

	def ready(self):
		(self.root / "etc/apache2/sites-available").mkdir(parents=True)
		(self.root / "etc/apache2/sites-available/shop.example.com.conf").write_text(CONFIG.format(name="shop.example.com"))
		(self.root / "etc/systemd/system").mkdir(parents=True)
		(self.root / "etc/systemd/system/shop.example.com.service").write_text("[Service]\n")

	def mailed(self, last, then, **more):
		"""[(days before (below 0: after) its last day, subject, whether the note is in it)] from 20 days before to 3 after"""
		found = []
		expiry.save(self.system, "shop.example.com", day(20), then, note="My note", **more)
		for ahead in range(24):
			before = len(self.sent)
			expiry.run(self.system, today=TODAY + timedelta(days=ahead))
			expiry.run(self.system, today=TODAY + timedelta(days=ahead))
			found += [(20 - ahead, subject.split("] ")[1], "My note" in self.body) for subject in self.sent[before:]]
		self.assertEqual([item[0] for item in found], last, found)
		return found

	def test_when_each_is_mailed_and_with_the_note(self):
		self.ready()
		# Only the message: on its last day alone
		self.assertTrue(self.mailed([0], "page")[0][2])
		# Stopped: before it, the day before, and a report of what was done, without the note
		found = self.mailed([14, 1, -1], "stop")
		self.assertEqual([item[2] for item in found], [True, True, False])
		self.assertIn("is stopped on", found[0][1])
		self.assertIn("What was done:\n- shop.example.com: its service is stopped", self.body)
		self.assertNotIn("isitors", self.body)
		# Only reminded of: on its last day
		self.assertTrue(self.mailed([0], "remind")[0][2])
		# The first turned off: only the day before, and the report
		expiry.save_alerts(self.system, {"days": 0})
		self.mailed([1, -1], "stop")

	def test_a_deletion_is_reported_as_it_went(self):
		self.ready()
		databases = [{"engine": "mssql", "database": name, "connection": "one", "host": "x"} for name in ("shop", "stuck", "shared")]

		def gone(system, *_):
			system.warn("stuck could not be deleted: in use. Delete it on the SQL Server page.")
			return ["shared (other.example.com uses it too)"]
		with mock.patch.object(expiry, "delete", side_effect=gone):
			self.mailed([14, 1, -1], "delete", certificates=True, databases=databases)
		for line in ("shop.example.com: deleted", "Certificates: revoked and removed", "The database shop: deleted", "The database stuck: not deleted",
		             "Kept: the database shared (other.example.com uses it too)", "Went wrong: stuck could not be deleted"):
			self.assertIn("- " + line, self.body)
		self.assertNotIn("My note", self.body)

	def test_what_could_not_be_done_is_always_mailed_and_a_missed_last_day_after_it(self):
		self.ready()
		with mock.patch.object(expiry, "pages", return_value=["Apache refused"]):
			expiry.save(self.system, "shop.example.com", day(5), "page")
			expiry.run(self.system, today=TODAY + timedelta(days=5))
			expiry.run(self.system, today=TODAY + timedelta(days=6))
		self.assertEqual(len(self.sent), 2)
		self.assertIn("not all was done", self.sent[-1])
		# The server was off on its last day
		expiry.save(self.system, "shop.example.com", day(5), "page", note="My note")
		expiry.run(self.system, today=TODAY + timedelta(days=6))
		self.assertEqual(len(self.sent), 3)
		self.assertIn("has passed", self.sent[-1])
		self.assertIn("My note", self.body)

	def test_the_note_is_in_the_mail(self):
		expiry.save(self.system, "shop.example.com", day(20), "page", note="Send the data <to> them\nDelete it on Windows")
		expiry.run(self.system, today=TODAY + timedelta(days=20))
		self.assertIn("Your note:\nSend the data <to> them\nDelete it on Windows", self.body)
		self.assertIn("Send the data &lt;to&gt; them<br>Delete it on Windows", self.html)
		# Readable in a dark mail too: its text has the class the dark colours are given by
		self.assertRegex(self.html, r'class="tx"[^>]*>Send the data')
		with self.assertRaises(Stop):
			expiry.save(self.system, "shop.example.com", day(20), "page", note="x" * 501)

	def test_a_mail_not_sent_is_said_until_a_test_goes_through(self):
		(self.root / "var/lib/harbor").mkdir(parents=True, exist_ok=True)
		self.works = False
		found = expiry.test_mail(self.system, ["ops@example.com"])
		self.assertIn("no answer", found["error"])
		self.assertIn("no answer", json.loads((self.root / "var/lib/harbor/expiry-mail.json").read_text())["mail_error"]["error"])
		self.works = True
		found = expiry.test_mail(self.system, ["ops@example.com"])
		self.assertEqual((found["to"], found["error"]), (["ops@example.com"], ""))
		self.assertIn("TEST", found["subject"])
		self.assertFalse((self.root / "var/lib/harbor/expiry-mail.json").exists())


if __name__ == "__main__":
	unittest.main()
