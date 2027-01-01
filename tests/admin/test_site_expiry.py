"""A site's last day in the admin (Expiry… on its page): who may set it, what harbor is told, and what the page says"""
import ast
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest import mock
import urllib.error

from flask import Flask, abort, jsonify, request
from werkzeug.exceptions import HTTPException

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("vns_expiry_keep_alive", ROOT / "lib/keep_alive.py")
keep_alive = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(keep_alive)

APP_JS = ROOT / "admin/static/app.js"
SITE = "shop.example.com"


def day(offset):
	return (datetime.date.today() + datetime.timedelta(days=offset)).isoformat()


class RouteTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		(self.root / SITE).mkdir()
		self.audited, self.ran, self.forgotten, self.managed, self.admin = [], [], [], None, True
		tree = ast.parse((ROOT / "admin/app.py").read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("site_expiry", "api_site_expiry", "forget_expired_sites", "api_windows_site_expiry", "windows_folder_ok")]
		for node in nodes:
			node.decorator_list = []
		self.app = Flask(__name__)

		def run(argv, **_):
			self.ran.append(argv)
			return self.result
		self.result = types.SimpleNamespace(returncode=0, stdout="", stderr="")
		connection = {"id": "one", "host": "sql.example.com", "password": "secret"}
		self.ns = dict(os=os, json=json, datetime=datetime, abort=abort, jsonify=jsonify, request=request, app=self.app, HARBOR_SITES=str(self.root),
		               WEB_ROOT=str(self.root), EXPIRED_SITES=str(self.root / "expired-sites.json"), HARBOR_COMMAND="harbor", HARBOR_DIR="/", ADMIN_SITE="admin.example.com", re=re, WINDOWS_EXPIRY=str(self.root / "windows-expiry"),
		               subprocess=types.SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError), audit=self.audited.append,
		               me=lambda: {"username": "martin"}, require_admin=lambda: None if self.admin else abort(403), site_arg=lambda data: data["site"],
		               managed_by=lambda site: self.managed, target_arg=lambda site, data: data["target"] if data["target"] in ("staging", "iis") else abort(400),
		               parse_prod=lambda root, target: {"PROD_BINDING": "staging.example.com", **({"PROD_TARGET": "windows"} if target == "iis" else {})}, error=lambda message, status=400: (jsonify(error=message), status),
		               forget_made_by=lambda kind, name: self.forgotten.append(name), linux_users_changed=lambda: None,
		               delete_databases_env=lambda data, site: {"VNS_DELETE_DATABASES": json.dumps([{"engine": "mssql", "database": name, "connection": connection, "unit": site}
		                                                                                      for name in data["databases"]])} if data["databases"] else None)
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "site expiry", "exec"), self.ns)
		self.app.add_url_rule("/api/sites/<name>/expiry", view_func=self.ns["api_site_expiry"], methods=["PUT", "DELETE"])
		self.app.add_url_rule("/api/windows-expiry/<name>/<path:folder>", view_func=self.ns["api_windows_site_expiry"], methods=["PUT", "DELETE"])
		self.app.errorhandler(HTTPException)(lambda exc: (jsonify(error=exc.description), exc.code))
		self.client = self.app.test_client()

	def put(self, site=SITE, **data):
		return self.client.put(f"/api/sites/{site}/expiry", json=data).status_code

	def test_a_deletion_needs_the_name_typed_and_keeps_no_password(self):
		self.assertEqual(self.put(last_day=day(9), then="delete", databases=["shop"]), 400)
		self.assertEqual(self.ran, [])
		self.assertEqual(self.put(last_day=day(9), then="delete", databases=["shop"], certificates=True, confirmation=SITE), 200)
		argv = self.ran[0]
		self.assertIn("--certificates", argv)
		self.assertEqual(json.loads(argv[argv.index("--databases") + 1]), [{"engine": "mssql", "database": "shop", "connection": "one", "host": "sql.example.com"}])
		self.assertNotIn("secret", " ".join(argv))

	def test_a_message_and_no_date_any_more(self):
		self.assertEqual(self.put(last_day=day(9), then="page"), 200)
		self.assertNotIn("--databases", self.ran[0])
		self.assertEqual(self.client.delete(f"/api/sites/{SITE}/expiry").status_code, 200)
		self.assertEqual(self.ran[1][-1], "--off")
		self.assertEqual(len(self.audited), 2)

	def test_an_environment_alone_by_its_binding(self):
		put = lambda target, **data: self.client.put(f"/api/sites/{SITE}/expiry?target={target}", json={"last_day": day(9), "then": "delete", "databases": [], **data}).status_code
		self.assertEqual(put("staging", confirmation=SITE), 400)
		self.assertEqual(put("iis", confirmation="staging.example.com"), 400)
		self.assertEqual(put("other", confirmation="staging.example.com"), 400)
		self.assertEqual(self.ran, [])
		self.assertEqual(put("staging", confirmation="staging.example.com"), 200)
		self.assertEqual(self.ran[0][5:7], ["--env", "staging"])
		self.assertIn("staging", self.audited[0])

	def test_a_listed_windows_site_shows_the_message_or_is_reminded_of(self):
		"""It could only be reminded of: IIS shows app_offline.htm in place of a .NET app (1.6.52)"""
		put = lambda **data: self.client.put("/api/windows-expiry/iis/Old Shop", json={"last_day": day(9), **data}).status_code
		self.assertEqual(put(then="stop"), 400)
		self.assertEqual(put(then="delete"), 400)
		self.assertEqual(self.ran, [])
		self.assertEqual(put(then="page"), 200)
		self.assertEqual(self.ran[-1][self.ran[-1].index("--then") + 1], "page")
		self.assertIn("visitors see that it has expired", self.audited[-1])
		self.assertEqual(put(), 200)
		self.assertEqual(self.ran[-1][self.ran[-1].index("--then") + 1], "remind")

	def test_an_environment_on_windows_is_never_stopped_or_deleted(self):
		put = lambda **data: self.client.put(f"/api/sites/{SITE}/expiry?target=iis", json={"last_day": day(9), **data}).status_code
		self.assertEqual(put(then="stop"), 400)
		self.assertEqual(put(then="delete", confirmation="iis"), 400)
		self.assertEqual(put(then="remind", note="x" * 501), 400)
		self.assertEqual(self.ran, [])
		self.assertEqual(put(then="remind", note=" Delete it on Windows "), 200)
		self.assertIn("--note=Delete it on Windows", self.ran[0])

	def test_a_site_can_be_stopped_without_the_message_or_only_reminded_of(self):
		for then in ("stop", "remind"):
			self.assertEqual(self.put(last_day=day(9), then=then), 200)
			self.assertEqual(self.ran[-1][self.ran[-1].index("--then") + 1], then)
		(self.root / SITE / "expiry.json").write_text(json.dumps({"last_day": day(-1), "then": "stop", "shown": True}))
		self.assertTrue(self.ns["site_expiry"](SITE)["stopped"], "so it is no problem that it is")
		for then, shown, says in (("page", True, True), ("delete", True, True), ("page", False, False), ("stop", True, False), ("remind", True, False)):
			(self.root / SITE / "expiry.json").write_text(json.dumps({"last_day": day(-1), "then": then, "shown": shown}))
			self.assertEqual(self.ns["site_expiry"](SITE)["shown"], says, then)

	def test_a_user_is_not_sent_the_last_day_nor_its_note(self):
		source = (ROOT / "admin/app.py").read_text()
		self.assertIn('"locked": None, "env_locks": {}, "expiry": None}', source)
		self.assertIn('[{**env, "expiry": None} for env in environments]', source)

	def test_what_is_refused(self):
		for data in ({}, {"last_day": "soon", "then": "page"}, {"last_day": day(1)}, {"last_day": 5, "then": "page"}):
			self.assertEqual(self.put(**data), 400, data)
		self.assertEqual(self.put("admin.example.com", last_day=day(9), then="page"), 400)
		self.managed = {"host": "x"}
		self.assertEqual(self.put(last_day=day(9), then="page"), 400)
		self.managed, self.admin = None, False
		self.assertEqual(self.put(last_day=day(9), then="page"), 403)
		self.assertEqual(self.ran, [])

	def test_the_days_left_and_a_file_that_cannot_be_read(self):
		path = self.root / SITE / "expiry.json"
		self.assertIsNone(self.ns["site_expiry"](SITE))
		path.write_text(json.dumps({"last_day": day(-1), "then": "page", "databases": [{"database": "shop"}]}))
		found = self.ns["site_expiry"](SITE)
		self.assertEqual((found["days"], found["databases"]), (-1, ["shop"]))
		path.write_text("[]")
		self.assertIsNone(self.ns["site_expiry"](SITE))

	def test_sites_the_job_deleted_are_forgotten_not_one_made_again(self):
		(self.root / "expired-sites.json").write_text(json.dumps([SITE, "gone.example.com"]))
		self.ns["forget_expired_sites"]()
		self.assertEqual(self.forgotten, ["gone.example.com"])
		self.assertFalse((self.root / "expired-sites.json").exists())


class KeepAliveTests(unittest.TestCase):
	def test_the_page_of_a_site_past_its_last_day_is_no_problem(self):
		with tempfile.TemporaryDirectory() as folder:
			(Path(folder) / SITE).mkdir()
			self.assertFalse(keep_alive.expired(SITE + "/prod", sites=Path(folder)))
			(Path(folder) / SITE / "expiry.json").write_text(json.dumps({"shown": True}))
			self.assertTrue(keep_alive.expired(SITE + "/prod", sites=Path(folder)))
			(Path(folder) / SITE / "expiry.json").rename(Path(folder) / SITE / "expiry.staging.json")
			self.assertTrue(keep_alive.expired(SITE + "/staging", sites=Path(folder)))
			self.assertFalse(keep_alive.expired(SITE + "/prod", sites=Path(folder)))
			# Only stopped: its 503 is meant, and no 503 behind the message is
			self.assertFalse(keep_alive.expired(SITE + "/staging", "HTTP 503", Path(folder)))
			(Path(folder) / SITE / "expiry.staging.json").write_text(json.dumps({"shown": True, "then": "stop"}))
			self.assertTrue(keep_alive.expired(SITE + "/staging", "HTTP 503", Path(folder)))
		for shown, works in ((True, True), (False, False)):
			opener = mock.Mock()
			opener.open.side_effect = lambda request, timeout: (_ for _ in ()).throw(urllib.error.HTTPError(request.full_url, 410, "Gone", {}, None))
			with mock.patch.object(keep_alive, "environment_urls", return_value=[(SITE + "/prod", "http://www.example.com/")]), \
					mock.patch.object(keep_alive, "windows_urls", return_value=[]), mock.patch.object(keep_alive, "expired", return_value=shown), \
					mock.patch.object(keep_alive.working, "busy", return_value=False):
				self.assertEqual(keep_alive.warm_environments(opener=opener), works)

	def test_harbors_page_for_an_expired_site_is_no_problem_when_another_server_shows_it(self):
		# A Windows server's listed site whose address is a member's now: its last day is known there alone
		page = (Path(keep_alive.__file__).parent / "site_expired.htm").read_bytes()
		for code, body, error in ((410, page, keep_alive.EXPIRED), (503, page, keep_alive.EXPIRED), (410, b"<h1>Gone</h1>", "HTTP 410"), (500, page, "HTTP 500")):
			with self.subTest(code=code, error=error):
				opener = mock.Mock()
				opener.open.side_effect = urllib.error.HTTPError("https://www.example.com/", code, "", {}, io.BytesIO(body))
				self.assertEqual(keep_alive.answer(opener, "https://www.example.com/"), error)
		# Nothing to report, but said as expired, so the admin counts it as down
		opener.open.side_effect = lambda request, timeout: (_ for _ in ()).throw(urllib.error.HTTPError(request.full_url, 410, "", {}, io.BytesIO(page)))
		with tempfile.TemporaryDirectory() as folder, mock.patch.object(keep_alive, "environment_urls", return_value=[]), \
				mock.patch.object(keep_alive, "windows_urls", return_value=[("windows/win/shop", "http://www.example.com/")]):
			found, results = [], Path(folder) / "environments.json"
			self.assertTrue(keep_alive.warm_environments(opener=opener, results=results, found=found))
			saved = json.loads(results.read_text())["windows/win/shop"]
		self.assertEqual((saved["state"], saved["expired"], found[0]["problems"]), ("active", True, {}))


@unittest.skipUnless(shutil.which("node"), "node is needed")
class PageTests(unittest.TestCase):
	def test_a_date_typed_and_the_weeks_of_a_month(self):
		text = APP_JS.read_text()
		code = text[text.index("const isoDay ="):text.index("// { box, value() }")]
		harness = code + """
const weeks = (year, month) => { const days = monthDays(year, month); return [isoDay(days[0]), isoDay(days[41]), days[0].getDay()]; };
console.log(JSON.stringify({ typed: ["14.01.2027", "1/2/2027", "29.02.2028", "31.02.2027", "29.02.2027", "14.13.2027", "14.01.27", ""].map(typedDay),
	february: weeks(2027, 1), august: weeks(2027, 7) }));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		found = json.loads(result.stdout)
		self.assertEqual(found["typed"], ["2027-01-14", "2027-02-01", "2028-02-29", "", "", "", "", ""])
		self.assertEqual(found["february"], ["2027-02-01", "2027-03-14", 1], "one that starts on a Monday")
		self.assertEqual(found["august"], ["2027-07-26", "2027-09-05", 1], "one that starts on a Sunday")

	def test_a_date_already_set_can_be_opened(self):
		# The date field reads the choice as it is made, when it has a date: the choice is there before it
		text = APP_JS.read_text()
		body = text[text.index("function askExpiry("):]
		body = body[:body.index("\n}\n")]
		self.assertLess(body.index("const cards ="), body.index("dateField("))
		self.assertLess(body.index("const chosen ="), body.index("dateField("))

	def test_a_click_in_the_date_opens_the_calendar_and_it_has_no_focus_before(self):
		text = APP_JS.read_text()
		body = text[text.index("function dateField("):]
		body = body[:body.index("\n}\n")]
		self.assertRegex(body, r'field\.addEventListener\("click"[^}]*?\n(?:.*\n)*?\t\topen\(\);')
		self.assertIn('input.dataset.noFocus = "1"', body)
		self.assertIn("input:not([data-no-focus])", text)
		# Its arrows draw it anew: a click on one is still a click in it, and does not close it
		self.assertIn("event.composedPath().includes(panel)", body)
		# Never a day before yesterday (Now), nor before today for a deletion, but for the one a site past its last day has
		self.assertIn("day < min() && day !== kept()", body)
		self.assertIn('min: () => chosen() === "delete" ? today() : yesterday()', text)
		self.assertIn('kept: () => chosen() === "delete" ? "" : current?.last_day || ""', text)
		self.assertIn('["Now", () => dayOf(yesterday()), () => chosen() !== "delete"]', text)

	def test_an_environments_last_day_has_a_place_of_its_own_in_the_list(self):
		# It stood in the environment's head, a column too narrow for it, and lay over its state
		text = APP_JS.read_text()
		body = text[text.index("function compactEnvironmentRow("):text.index("// ---- Needs attention on the overview")]
		self.assertNotIn("if (expiry) head.append(expiry)", body)
		self.assertIn('el("span", { className: "env-where" }, ...(folder ? [folder] : []), expiry)', body)
		self.assertIn('if (expiry && siteLayout !== "list") head.append(el("span", { className: expiry.className.replace("badge expiry", "expiry-icon")', body)
		self.assertIn("(where || row).append(badge)", body)
		css = (ROOT / "admin/static/style.css").read_text()
		self.assertIn(".cards.list .site-link-group.compact > .env-folder, .cards.list .site-link-group.compact > .env-where { grid-column: 3;", css)

	def test_the_badge_and_who_has_the_button(self):
		text = APP_JS.read_text()
		code = text[text.index("const daysAway ="):text.index("// What was typed as")] + text[text.index("const expiryDay ="):text.index("const EXPIRY_CHOICES")]
		days = text[text.index("function formatDay("):]
		harness = """
const el = (tag, props) => ({ tag, ...props });
let currentUser = { admin: true };
const tonedButton = (label) => ({ label, classList: { add() {} } });
%s
%s
const badge = (days, then) => { const made = expiryBadge({ last_day: "2027-12-31", days, then }); return [made.className, made.textContent, made.title]; };
const isolated = (site, env) => { const mark = envExpiryMark({ expiry: site && { last_day: site } }, { expiry: { last_day: env, days: 5, then: "delete" } }); return mark && mark.title; };
const has = (site) => Boolean(siteExpiryControl(site));
const found = { far: badge(40, "page"), near: badge(9, "delete"), stops: badge(9, "stop"), last: badge(0, "delete"), windows: badge(1, "remind"), past: badge(-1, "page"), alone: [isolated(null, "2027-12-31"), isolated("2028-01-31", "2027-12-31") !== null, isolated("2027-11-30", "2027-12-31")],
	tones: [[14, "delete"], [5, "page"], [4, "delete"], [2, "remind"], [1, "page"], [0, "stop"], [-1, "page"], [-1, "remind"], [9, "page", "failed"]].map(([days, then, error]) => expiryTone({ days, then, error })),
	counted: [daysAway("2027-12-31", "2027-12-22"), expiryWhen(9)],
	open: has({}), locked: has({ locked: {} }), lockedWith: has({ locked: {}, expiry: { days: 9 } }), managed: has({ managed_by: {} }), harbor: has({ admin: true }) };
currentUser = { admin: false };
found.user = has({});
console.log(JSON.stringify(found));
""" % (days[:days.index("\n}\n") + 3], code)
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		found = json.loads(result.stdout)
		self.assertEqual(found["far"][:2], ["badge expiry", "Expires after 31.12.2027"])
		self.assertIn("Expires in 40 days, after 31.12.2027", found["far"][2])
		self.assertEqual(found["near"][:2], ["badge expiry soon", "Deleted in 9 days"])
		self.assertIn("Deleted in 9 days, after 31.12.2027, with its environments", found["near"][2])
		self.assertEqual([found[key][1] for key in ("stops", "last", "windows")], ["Stopped in 9 days", "Deleted tonight", "Expires tomorrow"])
		self.assertEqual(found["last"][0], "badge expiry past", "red when it is there")
		self.assertEqual(found["tones"], ["info", "info", "warn", "warn", "bad", "bad", "bad", "bad", "bad"])
		self.assertEqual(found["counted"], [found["near"][1].split(" ", 1)[1]] * 2, "the same number of days as the date field says")
		self.assertEqual(found["past"][:2], ["badge expiry past", "Expired"])
		self.assertNotIn("environments", found["alone"][0])
		self.assertEqual(found["alone"][1:], [True, None], "not said where the site's comes first")
		# Locked (1.6.52): only with a last day, which is changed there; what it does waits until it is unlocked
		self.assertEqual([found[key] for key in ("open", "locked", "lockedWith", "managed", "harbor", "user")], [True, False, True, False, False, False])

	def test_a_windows_sites_card_says_its_last_day_once(self):
		"""kindBadges and windowsSiteBadges each put it there, on every Windows site whose kind is known"""
		text = APP_JS.read_text()
		code = text[text.index("function kindBadges("):text.index("function httpsLock(")] + text[text.index("function windowsSiteBadges("):text.index("// Where a Windows site is reached")]
		harness = """
const el = (tag, props, ...children) => ({ tag, dataset: {}, ...props, children, append(...more) { this.children.push(...more); } });
const currentUser = { admin: true }, kindLabel = { umbraco: "Umbraco" }, versionColors = 8;
const dotnetBadge = () => el("span", { textContent: ".NET" }), expiryBadge = () => el("span", { textContent: "Expires" });
%s
const words = (site) => windowsSiteBadges(site).children.map((badge) => badge.textContent);
const expiry = { last_day: "2027-03-01" };
console.log(JSON.stringify([words({ kind: "umbraco", umbraco_version: "7.15.11", framework: "4.5.2", expiry }), words({ expiry }), words({ kind: "umbraco" })]));
""" % code
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [["Umbraco", "v7.15.11", ".NET Framework 4.5.2", "Windows", "Expires"], ["Windows", "Expires"], ["Umbraco", "Windows"]])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class LockedPageTests(unittest.TestCase):
	def test_a_locked_sites_page_keeps_expiry(self):
		"""Expiry… came on a locked site's page and was taken away again with every button that changes it (1.6.52)"""
		text = APP_JS.read_text()
		code = text[text.index("const LOCKED_LABELS"):text.index("// A lock is the administrators'")]
		harness = r"""
const button = (text, className = "") => ({ textContent: text, className, removed: false, matches: (selector) => selector.split(", ").some((part) => className && part === "." + className), remove() { this.removed = true; } });
const buttons = [button("Expiry…"), button("Restart"), button("Backend"), button("Locked", "lock-toggle")];
const root = { querySelectorAll: (selector) => selector === "button" ? buttons : selector === ".script-menu" ? [] : [] };
""" + code + r"""
lockedButtons(root);
console.log(JSON.stringify(buttons.filter((item) => !item.removed).map((item) => item.textContent)));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True)
		self.assertEqual(json.loads(result.stdout), ["Expiry…", "Backend", "Locked"])


if __name__ == "__main__":
	unittest.main()
