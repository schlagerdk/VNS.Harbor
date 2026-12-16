"""Umbraco access in the admin: Harbor decides of every call the package makes for an Umbraco user"""
import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.parse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "lib"))
import access  # noqa: E402
from harbor.core import system as core_system  # noqa: E402
from harbor.core.system import RecordingSystem, Stop  # noqa: E402
from harbor.umbraco import access as umbraco_access, ai, backoffice  # noqa: E402

PLUGIN = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
SITE, ANNA, BO = "shop.example.com", "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"
API = "/api/harbor/v1/"


class HarborDecidesTests(unittest.TestCase):
	"""The package's own routes, as Flask has them"""
	def setUp(self):
		from flask import Flask, abort, g, jsonify, request
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.system = RecordingSystem(root=Path(folder.name))
		patch = mock.patch.object(core_system, "System", lambda: self.system)
		patch.start()
		self.addCleanup(patch.stop)
		(Path(folder.name) / SITE).mkdir()
		self.app, self.audits, self.env, self.started, self.me, self.signed_out = Flask(__name__), [], "main", [], None, []
		self.app.testing, self.locks = True, {}
		self.app.logger.disabled = True
		names = {"harbor_user_route", "umbraco_rights", "umbraco_refused", "umbraco_may", "harbor_api_access", "harbor_api_for", "harbor_api_site", "harbor_api_sync", "harbor_api_diff_args",
				 "harbor_api_sync_diff", "harbor_api_sync_files", "harbor_api_changes", "harbor_api_task", "api_umbraco_access", "api_umbraco_sites", "umbraco_access_save", "umbraco_syncs", "umbraco_changes", "umbraco_access_everywhere", "umbraco_users_on", "umbraco_same_user", "api_umbraco_access_elsewhere", "require_umbraco_access", "umbraco_ai_lenders", "umbraco_ai_user"}
		tree = ast.parse((ROOT / "admin/app.py").read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names
				 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("HARBOR_CHANGES", "UMBRACO_EDITS")]
		self.cfg = {"user": "root", "name": "Martin", "users": [{"id": "u_1", "username": "anna", "role": "user", "web": True, "version": 1, "sites": {SITE: {"envs": ["main"], "actions": ["ai"]}}},
			{"id": "u_2", "username": "bo", "role": "user", "web": True, "sites": {SITE: {"envs": ["main"], "actions": ["files"]}}}]}
		reach = lambda *args: [{"id": "staging", "environment": "Staging", "settings": True, "data": ["content"]}, {"id": "test", "environment": "Test", "settings": False, "data": ["media"]}]  # noqa: E731
		self.users = [{"key": ANNA, "name": "Anna", "email": "anna@example.com", "groups": [], "active": True, "sections": []}]

		def build(payload):
			self.started.append(payload)
			raise Stop("started")
		self.ns = {"app": self.app, "HARBOR_API": API, "g": g, "request": request, "jsonify": jsonify, "abort": abort, "os": os, "re": re, "json": json, "WEB_ROOT": folder.name, "ADMIN_SITE": "admin.example.com",
			"error": lambda message, status=400: (jsonify(error=message), status), "main_environment": lambda site: "Development", "harbor_api_destinations": reach, "harbor_api_sources": reach,
			"harbor_api_setup": lambda *args: {}, "add_sync_history": lambda *args: None, "recent_syncs": lambda *args, **options: ["a sync"], "build_command": build,
			"history_folders": lambda site: {"main": "x"}, "parse_prod": lambda root, target: {}, "harbor_changes_here": lambda site, key, folder, action, given, who: jsonify(did=action),
			"site_history": mock.Mock(by=lambda kind, who: ":" + who), "access": access, "cfg": self.cfg, "site_arg": lambda data: data["site"], "SESSIONS": {},
			"SESSIONS_LOCK": mock.MagicMock(), "backoffice_environment": lambda site: self.env, "managed_by": lambda site: None, "umbraco_ai_why": lambda site, env: "", "umbraco_ai_there": lambda site, env: "",
			"umbraco_ai_folder": lambda site, env: "x", "ai_works_for": lambda user: user["id"] not in self.signed_out, "me": lambda: self.me or access.root_user(self.cfg), "is_admin": lambda: not self.me, "target_ids": lambda root: ["staging"], "env_lock": lambda site, env: self.locks.get(env),
			"require_admin": lambda: self.me and abort(403), "site_dirs": lambda: [SITE, "admin.example.com", "elsewhere.example.com"], "adopted_sites": lambda names: {"elsewhere.example.com"}, "audit": self.audits.append}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "app.py", "exec"), self.ns)

		@self.app.before_request
		def token():
			g.harbor_site = (SITE, self.env)

	def call(self, path, method="GET", key=ANNA, body=None, api=API + "user/"):
		response = self.app.test_client().open(api + path, method=method, json=body, headers={"X-Harbor-Umbraco-User": key} if key else {})
		return response.status_code, response.get_json(silent=True)

	def give(self, *rights, env="main", key=ANNA, **more):
		umbraco_access.set_users(self.system, SITE, env, {key: {"rights": list(rights), **more}})

	CALLS = {"sync.see": [("sync-diff?destination=staging&what=settings", "GET", None)],
			 "sync.history": [("sync-files?id=1", "GET", None)],
			 "sync.settings": [("sync", "POST", {"destination": "staging", "what": "settings"}), ("sync-diff?destination=staging&what=settings", "GET", None)],
			 "sync.data": [("sync", "POST", {"destination": "staging", "what": "data"}), ("sync-diff?destination=staging&what=data", "GET", None)],
			 "changes.see": [("changes", "GET", None), ("changes/versions?path=Views/Home.cshtml", "GET", None), ("changes/file?path=Views/Home.cshtml", "GET", None)],
			 "changes.accept": [("changes/accept", "POST", {"path": "Views/Home.cshtml"}), ("changes/rollback", "POST", {"path": "Views/Home.cshtml"})]}

	def status(self, path, method, body, **more):
		"""What a call answers: 403 refused; anything else (also an error of what it would start) was let through"""
		self.app.testing = False
		return self.call(path, method, body=body, **more)[0]

	def test_every_call_needs_its_own_right_and_no_other(self):
		for given in (None, *self.CALLS):
			self.give(*([given] if given else []))
			for right, calls in self.CALLS.items():
				allowed = right == given or (right, given) == ("sync.see", "sync.settings") or (right, given) == ("changes.see", "changes.accept")
				# Who sees sync sees what differs, and starts nothing
				sees = given == "sync.see" and right.startswith("sync.")
				for path, method, body in calls:
					with self.subTest(given=given, path=path, body=body):
						(self.assertNotEqual if allowed or sees and path.startswith("sync-diff") else self.assertEqual)(self.status(path, method, body), 403)
			# The steps of a sync: those who may start one
			self.assertEqual(self.status("task/abc", "GET", None), 404 if given in ("sync.settings", "sync.data") else 403)

	def test_the_steps_and_tabs_are_this_environments_alone(self):
		self.give(*umbraco_access.RIGHTS, env="test")
		self.assertEqual(self.call("access")[1], {"sync": {"see": False, "history": False, "settings": False, "data": False}, "changes": {"see": False, "accept": False}})
		self.env = "test"
		self.assertEqual(self.call("access")[1], {"sync": {"see": True, "history": True, "settings": True, "data": True}, "changes": {"see": True, "accept": True}})
		self.assertEqual(self.call("access", key=BO)[1]["sync"]["data"], False)
		self.assertEqual(self.call("access", key="")[1]["sync"]["data"], False)

	def test_the_dashboard_has_only_what_may_be_synced(self):
		self.assertEqual(self.call("site")[1]["destinations"], [])
		self.assertNotIn("site", self.call("site")[1])
		self.give("sync.settings")
		found = self.call("site")[1]
		self.assertEqual([(item["id"], item["settings"], item["data"]) for item in found["destinations"]], [("staging", True, [])])
		self.assertEqual((found["recent"], found["syncs"]), ([], True))
		self.give("sync.data")
		self.assertEqual([(item["id"], item["settings"], item["data"]) for item in self.call("site")[1]["destinations"]], [("staging", False, ["content"]), ("test", False, ["media"])])
		self.give("sync.see")
		found = self.call("site")[1]
		self.assertEqual([(item["id"], item["settings"], item["data"]) for item in found["destinations"]], [("staging", True, ["content"]), ("test", False, ["media"])])
		self.assertEqual((found["recent"], found["access"]["sync"]), ([], {"see": True, "history": False, "settings": False, "data": False}))
		# The history is its own
		self.give("sync.history")
		found = self.call("site")[1]
		self.assertEqual((found["destinations"], found["sources"], found["recent"]), ([], [], ["a sync"]))

	def test_an_older_package_goes_on_until_access_is_chosen(self):
		"""It names no user and decides itself; once Harbor decides, it would be a way past it"""
		self.assertEqual(len(self.call("site", key="", api=API)[1]["destinations"]), 2)
		# Never sent on to another address: the package follows no redirect
		for calls in self.CALLS.values():
			for path, method, body in calls:
				self.assertNotIn(self.status(path, method, body, key="", api=API), (308, 403, 405), path)
		self.give("sync.see", env="test")
		self.assertEqual(len(self.call("site", key="", api=API)[1]["destinations"]), 2)
		self.give("sync.see")
		self.assertEqual(self.call("site", key="", api=API)[1]["destinations"], [])
		self.assertEqual(self.status("sync", "POST", {"destination": "staging", "what": "data"}, key="", api=API), 403)
		self.assertEqual(self.status("changes", "GET", None, key="", api=API), 403)

	def admin(self, method="GET", users=None, why=None):
		def listed(*args):
			if why:
				raise Stop(why)
			return self.users
		with mock.patch.object(backoffice, "umbraco_users", listed):
			response = self.app.test_client().open(f"/api/sites/{SITE}/umbraco-access", method=method, json=None if users is None else {"users": users})
			return response.status_code, response.get_json()

	def test_access_is_listed_saved_and_audited(self):
		found = self.admin()[1]
		self.assertEqual((found["users"][0]["rights"], found["users"][0]["ai"]), ([], ""))
		# AI is lent by those who have it on the site
		self.assertEqual([user["id"] for user in found["ai"]["users"]], ["root", "u_1"])
		self.assertEqual(self.admin("POST", {ANNA: {"rights": ["sync.data"], "ai": "u_1", "name": "Anna"}})[0], 200)
		found = self.admin()[1]["users"][0]
		self.assertEqual((found["rights"], found["ai"]), (["sync.data"], "u_1"))
		self.assertEqual(self.audits, [f"Umbraco access on {SITE}: Anna may sync.data, AI as anna"])
		self.assertEqual(self.admin("POST", {ANNA: {"rights": [], "ai": "u_2"}})[0], 400)
		self.assertEqual(self.admin("POST", {ANNA: {"rights": ["everything"]}})[0], 400)
		self.assertEqual(self.admin("POST")[0], 400)
		self.assertEqual(self.admin(why="It runs an older package")[1], {"users": [], "why": "It runs an older package"})

	def test_a_user_is_given_the_same_on_every_environment(self):
		"""Each has its own users: Anna is another key on staging, not there on test, and production cannot list its users"""
		there, cleo = "22222222-2222-3333-4444-555555555555", "33333333-2222-3333-4444-555555555555"
		user = lambda key, name: {"key": key, "name": name, "email": f"{name}@Example.com", "login": name, "groups": [], "active": True, "sections": []}  # noqa: E731
		lists = {"main": self.users, "staging": [user(there, "Anna"), user(cleo, "Cleo")], "test": [user(cleo, "Cleo")]}
		self.ns["target_ids"] = lambda root: ["staging", "test", "production"]

		def listed(system, site, environment):
			if environment not in lists:
				raise Stop("It runs an older package")
			return lists[environment]
		self.give("sync.data", env="staging", key=cleo, name="Cleo")
		ai.set_mode(self.system, SITE, "staging", "any")
		ai.open_session(self.system, SITE, "staging", ai.ticket(self.system, SITE, "staging", "u_1"), cleo, "Cleo")

		def save(item, everywhere=(ANNA,)):
			with mock.patch.object(backoffice, "umbraco_users", listed):
				response = self.app.test_client().post(f"/api/sites/{SITE}/umbraco-access", json={"users": {ANNA: {"name": "Anna", "email": "anna@example.com", **item}}, "everywhere": list(everywhere)})
				return response.status_code, response.get_json()
		# u_1 has AI on main alone
		code, found = save({"rights": ["sync.settings"], "ai": "u_1"})
		self.assertEqual(code, 200)
		self.assertEqual({each["id"]: (each["given"], each["missing"], each["without_ai"], each["why"]) for each in found["elsewhere"]}, {
			"staging": ({ANNA: "Anna@Example.com"}, [], ["Anna"], ""), "test": ({}, ["Anna"], [], ""), "production": ({}, [], [], "It runs an older package")})
		self.assertEqual(umbraco_access.rights(self.system, SITE, "staging", there), {"sync.settings"})
		# The others there keep what they have, and an environment where nothing was given is not chosen for
		self.assertEqual(umbraco_access.rights(self.system, SITE, "staging", cleo), {"sync.data"})
		self.assertEqual([item["key"] for item in ai.links(self.system, SITE, "staging")], [cleo])
		self.assertFalse(umbraco_access.chosen(self.system, SITE, "test") or umbraco_access.chosen(self.system, SITE, "production"))
		# Only here when it is not asked for, and taken away everywhere too
		save({"rights": []}, everywhere=())
		self.assertEqual(umbraco_access.rights(self.system, SITE, "staging", there), {"sync.settings"})
		save({"rights": []})
		self.assertEqual(umbraco_access.rights(self.system, SITE, "staging", there), set())
		self.assertEqual(save({"rights": []}, everywhere=(BO,))[0], 400)
		# Remembered on main, until they are given something else on one of them
		def users(env):
			self.env = env
			with mock.patch.object(backoffice, "umbraco_users", listed):
				return {user["name"]: user for user in self.app.test_client().get(f"/api/sites/{SITE}/umbraco-access").get_json()["users"]}

		def on_staging(rights):
			self.env = "staging"
			with mock.patch.object(backoffice, "umbraco_users", listed):
				self.assertEqual(self.app.test_client().post(f"/api/sites/{SITE}/umbraco-access", json={"users": {
					there: {"name": "Anna", "email": "Anna@Example.com", "rights": rights}, cleo: {"name": "Cleo", "rights": ["sync.see"]}}}).status_code, 200)
		save({"rights": ["sync.data"]})
		self.assertTrue(users("main")["Anna"]["everywhere"])
		self.assertEqual([user["follows"] for user in users("staging").values()], [True, False])
		# Another user's change there, and theirs saved as it was, change nothing of it
		on_staging(["sync.data"])
		self.assertTrue(users("main")["Anna"]["everywhere"])
		on_staging(["sync.settings"])
		self.assertEqual((users("main")["Anna"]["everywhere"], users("main")["Anna"]["rights"], users("staging")["Anna"]["follows"]), (False, ["sync.data"], False))
		self.env = "main"
		# Nothing at all is remembered as well
		save({"rights": []})
		self.assertTrue(users("main")["Anna"]["everywhere"])
		self.assertEqual(umbraco_access.part(self.system, SITE, "", "ANNA@example.com"), ANNA)
		self.assertEqual(umbraco_access.users(self.system, SITE, "main"), {})
		# From the main site alone
		self.env = "staging"
		self.assertEqual(save({"rights": []})[0], 400)
		self.assertEqual(self.app.test_client().get(f"/api/sites/{SITE}/umbraco-access/elsewhere").get_json(), {"users": {}})

	def test_an_environment_locked_alone_is_left_out_of_all(self):
		self.locks["staging"] = {"by": "martin"}
		with mock.patch.object(backoffice, "umbraco_users", lambda *args: self.users):
			found = self.app.test_client().post(f"/api/sites/{SITE}/umbraco-access", json={"users": {ANNA: {"name": "Anna", "rights": ["sync.see"]}}, "everywhere": [ANNA]}).get_json()
		self.assertEqual([(each["id"], each["given"], each["why"]) for each in found["elsewhere"]], [("staging", {}, "It is locked: unlock it first.")])
		self.assertFalse(umbraco_access.chosen(self.system, SITE, "staging"))

	def test_settings_lists_who_has_what_without_asking_a_site(self):
		self.give("sync.see", "changes.see", name="Anna")
		backoffice_json = self.system.path(f"/var/lib/harbor/sites/{SITE}/backoffice.json")
		backoffice_json.write_text(json.dumps({"main": "anna@example.com"}))
		# AI by any login, chosen before, is theirs until it is taken away
		ai.set_mode(self.system, SITE, "staging", "any")
		ai.open_session(self.system, SITE, "staging", ai.ticket(self.system, SITE, "staging", "u_1"), BO, "Bo")
		with mock.patch.object(backoffice, "umbraco_users", side_effect=AssertionError("asked")), mock.patch.object(backoffice, "site_named", lambda system, name: type("Site", (), {"name": name})):
			found = self.app.test_client().get("/api/umbraco-sites").get_json()
			self.me = self.cfg["users"][0]
			self.assertEqual(self.app.test_client().get("/api/umbraco-sites").status_code, 403)
		self.assertEqual(found, {"sites": {SITE: {"main": {"login": "anna@example.com", "login_ai": False, "people": [{"name": "Anna", "has": ["sync", "changes"]}]},
			"staging": {"login": "anna@example.com", "login_ai": False, "people": [{"name": "Bo", "has": ["ai"]}]}}}})

	def test_ai_by_the_backend_button_is_not_one_user_more(self):
		"""Chosen before 1.6.18 for the Backend button alone, and the same person given AI in the list: AI 2 for one
		(2026-12-16)"""
		self.give(env="staging", ai="root", name="Anna")
		with mock.patch.object(backoffice, "site_named", lambda system, name: type("Site", (), {"name": name})), mock.patch.object(backoffice, "backoffice_user", lambda *args: "anna@example.com"):
			ai.set_mode(self.system, SITE, "staging", "harbor")
			found = self.app.test_client().get("/api/umbraco-sites").get_json()["sites"][SITE]["staging"]
		self.assertEqual(found, {"login": "anna@example.com", "login_ai": True, "people": [{"name": "Anna", "has": ["ai"]}]})

	def test_the_list_counts_only_what_there_is_a_use_for(self):
		"""Given Settings on an environment that syncs to nowhere, or Changes where it is off: kept, but Umbraco access… says
		No access, and the list said Sync 1 (2026-12-16)"""
		self.give("sync.settings", "changes.see", env="staging", name="Anna")
		self.ns["harbor_api_destinations"] = lambda *args: []
		self.ns["history_folders"] = lambda site: {"main": "x", "staging": "y"}
		people = lambda: self.app.test_client().get("/api/umbraco-sites").get_json()["sites"][SITE]["staging"]["people"]  # noqa: E731
		with mock.patch.object(backoffice, "site_named", lambda system, name: type("Site", (), {"name": name})):
			self.assertEqual(people(), [{"name": "Anna", "has": ["changes"]}])
			self.ns["site_history"].tracked = lambda site, env: False
			self.assertEqual(people(), [])
			self.ns["harbor_api_destinations"] = self.ns["harbor_api_sources"]
			self.assertEqual(people(), [{"name": "Anna", "has": ["sync"]}])

	def test_on_which_environments_a_user_is_a_user_too(self):
		there = {**self.users[0], "key": BO, "email": "ANNA@example.com"}
		other = {"key": BO, "name": "Cleo", "email": "cleo@example.com"}
		self.ns["target_ids"] = lambda root: ["staging", "test", "production"]
		lists = {"main": self.users, "staging": [there], "test": [other]}

		def listed(system, site, environment):
			if environment not in lists:
				raise Stop("It did not answer")
			return lists[environment]
		with mock.patch.object(backoffice, "umbraco_users", listed):
			found = self.app.test_client().get(f"/api/sites/{SITE}/umbraco-access/elsewhere").get_json()
		self.assertEqual(found, {"users": {ANNA: ["staging"]}})

	def test_a_user_given_umbraco_access_gives_what_they_have_themselves(self):
		anna = self.cfg["users"][0]
		self.me = anna
		self.assertEqual(self.admin()[0], 403)
		anna["umbraco_access"] = True
		grant = anna["sites"][SITE] = {"envs": ["main"], "actions": ["sync_settings", "sync_data", "changes"]}
		# A sync from Umbraco reaches staging, where they have nothing
		self.assertEqual(self.admin()[1]["gives"], ["changes.see"])
		grant["envs"].append("staging")
		self.assertEqual(set(self.admin()[1]["gives"]), {"changes.see", "sync.data", "sync.history", "sync.see", "sync.settings"})
		self.assertEqual(self.admin("POST", {ANNA: {"rights": ["sync.data"]}})[0], 200)
		# To see sync is to see settings and data both
		grant["actions"].remove("sync_data")
		self.assertEqual(set(self.admin()[1]["gives"]), {"changes.see", "sync.history", "sync.settings"})
		self.assertEqual(self.admin("POST", {ANNA: {"rights": ["changes.accept"]}})[0], 403)
		# An environment they do not see
		self.env = "production"
		self.assertEqual(self.admin()[0], 403)

	def test_a_sync_the_site_is_not_set_up_for_is_not_offered(self):
		"""Sync was there to choose on a site with nowhere to sync to"""
		to = {"main": [{"id": "staging", "settings": True, "data": []}], "staging": [{"id": "test", "settings": False, "data": ["media"]}]}
		self.ns["harbor_api_destinations"] = lambda site, source: to.get(source, [])
		self.ns["harbor_api_sources"] = lambda site, env: [{"id": "staging"}] if env == "test" and to else []
		syncs = lambda env: self.ns["umbraco_syncs"](SITE, env)  # noqa: E731
		# What is given on main can be given on every environment
		self.assertEqual(syncs("main"), {"sync.see", "sync.history", "sync.settings", "sync.data"})
		self.assertEqual((syncs("staging"), syncs("test")), ({"sync.see", "sync.history", "sync.data"}, {"sync.see", "sync.history"}))
		to.clear()
		self.assertEqual(self.admin()[1]["syncs"], [])
		row = (ROOT / "admin/static/app.js").read_text().split("function umbracoAccessRow(")[1].split("\nfunction ")[0]
		self.assertIn("part.hidden = unused(right) ||", row)
		self.assertIn("on(right) && !unused(right)", row)
		# What it takes is said in its place, to those who could give it
		self.assertIn('!syncs.length && gives.some((right) => right.startsWith("sync."))', row)

	def test_the_line_says_all_a_user_has(self):
		text = (ROOT / "admin/static/app.js").read_text()
		says = "function umbracoAccessSays(" + text.split("function umbracoAccessSays(")[1].split("\n}")[0] + "\n}"
		for rights, line in ((["sync.see", "sync.history", "sync.settings", "sync.data", "changes.see", "changes.accept"], ["Sync settings & data", "See sync history", "See & accept changes", "AI"]),
				(["sync.see", "sync.settings", "sync.history"], ["Sync settings", "See sync history", "AI"]), (["sync.see", "sync.settings", "sync.data"], ["Sync settings & data", "AI"]),
				(["sync.see", "sync.history", "changes.see"], ["See sync", "See sync history", "See changes", "AI"]), (["sync.see"], ["See sync", "AI"]), (["sync.history"], ["See sync history", "AI"]), ([], ["AI"])):
			result = subprocess.run(["node", "-e", f"{says}\nconsole.log(JSON.stringify(umbracoAccessSays({json.dumps(rights)}, true)))"], capture_output=True, text=True)
			self.assertEqual((result.returncode, json.loads(result.stdout or "null")), (0, line), result.stderr)

	def test_several_users_are_given_the_same_at_once(self):
		"""Select: each choice is set on those chosen as if clicked on each, and what you may not give is not there"""
		text = (ROOT / "admin/static/app.js").read_text()
		code = "const UMBRACO_RIGHTS" + text.split("const UMBRACO_RIGHTS")[1].split("\n];")[0] + "\n];\nfunction umbracoAccessSeveral(" + text.split("function umbracoAccessSeveral(")[1].split("\n}")[0] + "\n}"
		harness = """
const el = (tag, options = {}, ...children) => ({ ...options, children, on: {}, addEventListener(kind, act) { this.on[kind] = act; } }), toolButton = (text) => el("button", { textContent: text });
const inputs = {}, UMBRACO_PARTS = { segment: (input, text, title) => { inputs[title || text] = input; return input.part = { input, classList: { toggle(name, on) { input[name] = on; } } }; }, segments: () => ({}), line: () => ({ querySelector: () => ({}) }) };
""" + code + """
const row = (rights, chosen) => ({ rights: new Set(rights), ai: "", picked: () => chosen, has(right) { return this.rights.has(right); }, give(right, on) { this.rights[on ? "add" : "delete"](right); },
	lend(id) { this.ai = id; }, lender() { return this.ai; }, elsewhere: () => false, everywhere: () => false, countOn() {}, inSettings: true });
const rows = [row(["sync.see", "changes.see"], true), row([], true), row([], false)], gives = ["sync.see", "sync.settings", "changes.see"];
const several = umbracoAccessSeveral({ ai: { users: [{ id: "root", name: "Martin" }] }, gives, syncs: ["sync.see", "sync.settings", "sync.data"], changes: "on" }, rows, () => {});
rows[0].picked = rows[1].picked = () => false;
several.draw();
const body = several.part.children[1], locked = [body.inert];
rows[0].picked = rows[1].picked = () => true;
several.draw();
locked.push(body.inert);
const see = inputs["See what is synced and what differs"], before = [see.checked, see.indeterminate];
see.checked = true; see.on.change();
rows[0].lend("root");
several.draw();
const ai = [inputs.On.checked, inputs.On.some, inputs.Off.checked, inputs.Off.some];
inputs.On.on.change();
ai.push(inputs.On.checked, inputs.On.some);
const none = umbracoAccessSeveral({ ai: { users: [] }, gives: ["changes.see"], syncs: [], changes: "off" }, rows, () => {});
console.log(JSON.stringify([before, [see.checked, see.indeterminate], rows.map((each) => [[...each.rights].sort(), each.ai]), "Sync data" in inputs, inputs.On.checked, several.any, none.any, ai, locked]));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [[False, True], [True, False], [[["changes.see", "sync.see"], "root"], [["sync.see"], "root"], [[], ""]], False, True, True, False, [False, True, False, False, True, False], [True, False]])

	def test_users_are_found_by_what_they_have(self):
		text = (ROOT / "admin/static/app.js").read_text()
		code = "\n".join(f"function {name}(" + text.split(f"function {name}(")[1].split("\n}")[0] + "\n}" for name in ("searchWords", "matchesWords", "umbracoAccessWords", "umbracoAccessFinds"))
		harness = code + """
const users = { anna: [["sync.see", "sync.data"], true, false, "Anna anna@gmail.com Editors", "Active"], bo: [["changes.see"], false, true, "Bo bo@mail.example.com Sensitive data", "Active"], cy: [[], false, false, "Cy cy@gmail.com Editors", "Inactive"] };
const find = (value) => Object.keys(users).filter((name) => { const [rights, ai, login, text, state] = users[name], words = umbracoAccessWords(rights, ai, login);
	return matchesWords(searchWords(value), (word) => umbracoAccessFinds(word, words, text, state)); }).join(" ");
console.log(JSON.stringify(Object.fromEntries(["ai", "AI", "!ai", "sync", "data", "settings", "changes", "chan", "accept", "login", "access", "!access", "gmail", "sync editors", "active", "inactive", "sensitive"].map((value) => [value, find(value)]))));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), {"ai": "anna", "AI": "anna", "!ai": "bo cy", "sync": "anna", "data": "anna", "settings": "", "changes": "bo", "chan": "bo", "accept": "", "login": "bo", "access": "anna bo",
			"!access": "cy", "gmail": "anna cy", "sync editors": "anna", "active": "anna bo", "inactive": "cy", "sensitive": "bo"})

	def test_changes_is_not_offered_where_it_is_off(self):
		from harbor.environments import remote
		off, prods, changes = set(), {"production": {"PROD_FOLDER": "www.example.com"}, "old": {"PROD_TARGET": "windows"}}, lambda env: self.ns["umbraco_changes"](SITE, env)  # noqa: E731
		self.ns.update(history_folders=lambda site: {"main": "x", "staging": "y"}, target_ids=lambda root: ["staging", "old"], parse_prod=lambda root, target: prods.get(target), urllib=urllib,
			via_response=lambda answer: self.ns["jsonify"](answer["body"]), site_history=mock.Mock(tracked=lambda site, env: env not in off))
		with self.app.app_context():
			self.assertEqual((changes("main"), changes("staging"), changes("old")), ("on", "on", "none"))
			off.add("main")
			self.assertEqual((changes("main"), changes("staging")), ("elsewhere", "on"))
			off.add("staging")
			self.assertEqual((changes("main"), changes("staging")), ("off", "off"))
			# On another server its own Harbor says it, and one that does not answer is not said to be off
			for answer, says in (({"body": {"count": 0, "off": True}}, "off"), ({"body": {"count": 2}}, "on"), (Stop("no answer"), "on")):
				with mock.patch.object(remote, "ask", side_effect=[answer]) as ask:
					self.assertEqual(changes("production"), says)
				self.assertEqual(ask.call_args.args[2:], ("production", "GET", "/api/sites/www.example.com/changes/count?env=main"))
		self.assertEqual(self.admin()[1]["changes"], "off")
		row = (ROOT / "admin/static/app.js").read_text().split("function umbracoAccessRow(")[1].split("\n}")[0]
		self.assertIn('right.startsWith("sync.") ? !syncs.includes(right) : changesOff', row)

	def test_a_user_gives_their_own_ai_and_is_not_told_whose_another_is(self):
		anna = self.cfg["users"][0]
		self.give("changes.accept", ai="root", name="Anna")
		self.me, anna["umbraco_access"] = anna, True
		found = self.admin()[1]
		self.assertEqual((found["users"][0]["ai"], [user["id"] for user in found["ai"]["users"]]), ("other", ["u_1"]))
		# What an administrator gave stays when they save, and can be taken away
		self.assertEqual(self.admin("POST", {ANNA: {"rights": ["changes.accept"], "ai": "other"}})[0], 200)
		self.assertEqual(umbraco_access.ai_user(self.system, SITE, "main", ANNA), "root")
		self.assertEqual(self.admin("POST", {ANNA: {"rights": [], "ai": "u_1"}})[0], 200)
		self.assertEqual(umbraco_access.ai_user(self.system, SITE, "main", ANNA), "u_1")
		self.assertEqual(self.admin("POST", {ANNA: {"rights": [], "ai": "root"}})[0], 400)

	def test_ai_is_offered_only_by_one_whose_claude_answers(self):
		"""A site a user makes gives them the right to AI, also one with no Claude to run it on"""
		self.me, self.cfg["users"][0]["umbraco_access"], self.signed_out = self.cfg["users"][0], True, ["u_1"]
		found = self.admin()[1]["ai"]
		self.assertEqual(found["users"], [])
		self.assertEqual((found["why"], found["sign_in"]), ("Sign in to Claude to give your AI here.", True))
		self.assertEqual(self.admin("POST", {ANNA: {"rights": [], "ai": "u_1"}})[0], 400)
		# Without AI on the site there is nothing to say
		self.cfg["users"][0]["sites"][SITE]["actions"] = ["files"]
		self.assertEqual(self.admin()[1]["ai"]["why"], "")
		tree = ast.parse((ROOT / "admin/app.py").read_text())
		node = next(node for node in tree.body if getattr(node, "name", "") == "ai_works_for")
		with tempfile.TemporaryDirectory() as folder:
			names = {"access": access, "os": os, "re": re, "AI_DIR": folder, "ai_harbor_token": lambda: "token"}
			exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), names)
			self.assertFalse(names["ai_works_for"]({"id": "u_1"}))
			self.assertTrue(names["ai_works_for"]({"id": "u_1", "ai_harbor": True}))
			(Path(folder) / "u_1").mkdir()
			(Path(folder) / "u_1/.credentials.json").write_text("{}")
			self.assertTrue(names["ai_works_for"]({"id": "u_1"}))

	def test_umbraco_access_is_given_with_the_web_server_alone(self):
		user = access.clean({"username": "anna", "role": "user", "web": True, "create_sites": True, "umbraco_access": True})
		self.assertTrue(access.umbraco_access(user))
		self.assertFalse(access.clean({"username": "anna", "role": "user", "umbraco_access": True})["umbraco_access"])
		self.assertFalse(access.umbraco_access(access.clean({"username": "anna", "role": "user", "web": True, "create_sites": True})))

	def ai_user(self, key=ANNA):
		with self.app.test_request_context(headers={"X-Harbor-Umbraco-User": key}):
			return self.ns["umbraco_ai_user"](SITE, "main")

	def test_ai_is_had_as_the_harbor_user_it_is_given_with(self):
		self.assertEqual(self.ai_user(), (None, ""))
		self.give(ai="u_1")
		self.assertEqual((self.ai_user()[0]["id"], self.ai_user()[1]), ("u_1", "access"))
		self.assertEqual(self.ai_user(BO), (None, ""))
		# No longer theirs to lend
		self.cfg["users"][0]["sites"][SITE]["actions"] = ["files"]
		self.assertEqual(self.ai_user(), (None, ""))

	def test_ai_by_any_login_is_in_the_list_and_taken_away_there(self):
		ai.set_mode(self.system, SITE, "main", "any")
		ai.open_session(self.system, SITE, "main", ai.ticket(self.system, SITE, "main", "u_1"), ANNA, "Anna")
		self.assertEqual(self.admin()[1]["users"][0]["ai"], "u_1")
		self.admin("POST", {ANNA: {"rights": []}})
		self.assertEqual((self.admin()[1]["users"][0]["ai"], self.ai_user()), ("", (None, "")))


class PackageAccessTests(unittest.TestCase):
	def test_the_package_decides_nothing_itself(self):
		sources = {path.name: path.read_text() for path in (ROOT / "nuget").glob("*.cs")}
		for name in ("HarborApiController.cs", "HarborChangesController.cs"):
			self.assertNotIn("AdminGroupAlias", sources[name])
			# Each call names the user, at an address an older Harbor, which would not check, does not have
			for call in re.findall(r"(?:Ask|AskHarbor)\(clients, connection, [^;]+;", sources[name]):
				self.assertTrue("AsUser" in call and "headers" in call or "path, content, headers, seconds" in call, call)
		self.assertNotIn("vnsHarbor", "".join(sources.values()))
		self.assertIn('command.Action != "users"', sources["UsersController.cs"])

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_the_tabs_are_away_until_harbor_says_they_are_theirs(self):
		source = re.sub(r"^import .*$|^export \{.*$", "", (PLUGIN / "condition.js").read_text(), flags=re.M).replace("export class", "class")
		script = r"""
const kept = new Map();
const sessionStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value), removeItem: (key) => kept.delete(key) };
const UMB_AUTH_CONTEXT = "auth", UMB_CURRENT_USER_CONTEXT = "user";
let user = "", seen = [], answer = {};
class UmbConditionBase {
	set permitted(value) { seen.push(value); }
	get permitted() { return seen.at(-1); }
	consumeContext(context, take) { take(context === "auth" ? { getLatestToken: async () => "t" } : { unique: user }); }
	observe(value, take) { take(undefined); take(value); }
}
const fetch = async () => ({ ok: true, json: async () => answer });
""" + source + r"""
const open = async (alias, who, said) => {
	user = who; answer = said; seen = [];
	new VnsHarborCondition(null, { config: { alias: "VNS.Harbor.Condition." + alias } });
	await new Promise((resolve) => setTimeout(resolve, 5));
	return seen;
};
const sync = (allowed, syncs = true) => ({ allowed, connected: true, reachable: true, site: { syncs } });
(async () => console.log(JSON.stringify({
	given: await open("HasDestinations", "anna", sync(true)), again: await open("HasDestinations", "anna", sync(true)), other: await open("HasDestinations", "bo", sync(false)),
	nothing: await open("HasDestinations", "anna", sync(true, false)), away: await open("HasDestinations", "bo", { allowed: true, connected: true, reachable: false }),
	sees: await open("Changes", "anna", { changes: { see: true } }), kept: await open("Changes", "anna", { reachable: false }), taken: await open("Changes", "anna", { changes: { see: false } }), old: await open("Changes", "bo", {}),
})))();"""
		found = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual({name: seen[-1] for name, seen in found.items()},
			{"given": True, "again": True, "other": False, "nothing": False, "away": False, "sees": True, "kept": True, "taken": False, "old": False})
		self.assertEqual(found["again"], [False, True, True], "there before Harbor answers")
		for name in ("other", "away", "old"):
			self.assertNotIn(True, found[name], "never for a moment to another")

	def test_one_who_only_sees_sync_has_no_button_to_start_one(self):
		dashboard = (PLUGIN / "dashboard.js").read_text()
		self.assertIn("settings: destination.settings && may.settings, data: may.data ? destination.data || [] : []", dashboard)
		self.assertIn("mine.settings || kinds ? this.#buttons(mine, kinds) : nothing", dashboard)
		self.assertIn("const destination = this.#mine(diff.destination);", dashboard)
		self.assertIn("const toSettings = may.settings && settings.length > 1, toData = may.data && data.length > 1;", dashboard)

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_a_sync_is_there_to_choose_once_see_sync_is(self):
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index('	const seesSync = rights.get("sync.see");')
		part = source[start:source.index('	const radio = (name', start)]
		script = """
const tried = (checked, hidden, then) => {
	const rights = new Map(["sync.see", "sync.settings", "sync.data"].map((right) => [right, { part: { hidden: hidden.includes(right) },
		input: { checked: checked.includes(right), addEventListener(name, listener) { this.press = listener; } } }]));
""" + part + """
	const see = rights.get("sync.see").input;
	if (then !== undefined) { see.checked = then; see.press(); }
	return [...rights.values()].map(({ input, part }) => (part.hidden ? "-" : "") + (input.checked ? "on" : "off")).join(" ");
};
console.log(JSON.stringify([tried([], []), tried([], [], true), tried(["sync.see", "sync.settings"], [], false), tried(["sync.settings"], []), tried(["sync.settings"], ["sync.see"]), tried([], ["sync.data"], true), tried(["sync.see", "sync.data"], ["sync.data"]), tried(["sync.see", "sync.data"], ["sync.data"], false)]));"""
		found = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(found, ["off -off -off", "on off off", "off -off -off", "on on off", "-off on off", "on off -off", "on off -on", "off -off -off"])

	def test_one_user_at_a_time_is_the_backend_buttons(self):
		"""Chosen on the user in the list, not typed beside it, and AI is not chosen a second place"""
		source = (ROOT / "admin/static/app.js").read_text()
		dialog = source[source.index("async function umbracoAccessDialog("):source.index("const backofficeLink = ")]
		self.assertIn("if (other.key !== user.key) other.leaveLogin();", dialog)
		self.assertIn('input: radio("login", "on", isLogin)', dialog)
		self.assertIn("leaveLogin: () => { login.off.checked = true;", dialog)
		self.assertNotIn("With your own AI", dialog)
		self.assertIn('if (word === "active") return state === "Active"', dialog)
		self.assertIn('part.scrollIntoView({ block: fits ? "nearest" : "start"', dialog)
		# Who cannot log in is folded away, but not the one the Backend button uses
		self.assertIn('user.state === "disabled" && !isLogin(user)', dialog)
		# The list does not change order with what they have
		self.assertIn("[...found.users].sort((a, b) => called(a).localeCompare(called(b))", dialog)

	@unittest.skipUnless(shutil.which("node"), "node is needed")
	def test_the_list_is_drawn_again_once_it_is_saved(self):
		"""Saved from Settings, its list is drawn again; from the site's page nothing more is run. The Backend button's user
		was run in its place ("action is not a function"), after all was saved"""
		source = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text(encoding="utf-8")
		dialog = source[source.index("async function umbracoAccessDialog("):]
		dialog = dialog[:dialog.index("\n}\n") + 3]
		script = """
const ran = [], sent = [];
const node = () => new Proxy(function () {}, { get: (t, k) => k in t ? t[k] : k === "value" ? "" : () => node(), set: (t, k, v) => { t[k] = v; return true; } });
const formDialog = { dataset: {} };
const el = (tag, props = {}) => Object.assign(node(), props);
const svgIcon = node, tonedButton = node, toast = () => {};
const isTarget = () => false, envKeyOf = () => "main", environmentLabel = () => "Live";
const api = async (url, options) => { sent.push(options); return {}; };
const run = (action) => { if (typeof action !== "function") throw new Error("run was given " + action); ran.push(action()); };
const openLoadingDialog = async () => [{ user: "old@example.com", ai: {} }, { users: [], why: "An older package" }];
let dialog;
const openFormDialog = (given) => { dialog = given; };
""" + dialog + """
(async () => {
	for (const after of [() => "drawn", null]) {
		await umbracoAccessDialog({ name: "example.com", environments: [] }, {}, after);
		dialog.fields[0].value = "";
		await dialog.submit();
	}
	console.log(JSON.stringify({ ran, sent: sent.filter(Boolean).length }));
})().catch((error) => { console.error(error.message); process.exit(1); });
"""
		done = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(done.returncode, 0, done.stderr)
		self.assertEqual(json.loads(done.stdout)["ran"], ["drawn"])

	def test_buttons_are_there_for_those_who_may(self):
		changes = (PLUGIN / "changes.js").read_text()
		self.assertIn("Boolean(chosen?.id) && this._accepts", changes)
		self.assertIn("!chosen.id && this._accepts", changes)
		self.assertIn("const acceptAll = !this._accepts ? nothing", changes)
		manifest = json.loads((PLUGIN / "umbraco-package.json").read_text())
		by_alias = {item["alias"]: item for item in manifest["extensions"]}
		self.assertIn({"alias": "VNS.Harbor.Condition.Changes"}, by_alias["VNS.Harbor.Changes"]["conditions"])
		self.assertIn("VNS.Harbor.Condition.Changes", by_alias)


if __name__ == "__main__":
	unittest.main()
