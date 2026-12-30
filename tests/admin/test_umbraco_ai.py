"""Harbor AI in Umbraco: Harbor answers a site's call only for the Harbor user behind the Umbraco user, and the package's
tab and chat"""
import ast
import base64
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
import remote_files  # noqa: E402
from harbor.core.system import RecordingSystem  # noqa: E402
from harbor.umbraco import ai  # noqa: E402

PLUGIN = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
SITE, ANNA, BO = "shop.example.com", "11111111-2222-3333-4444-555555555555", "99999999-2222-3333-4444-555555555555"


class HarborApiAiTests(unittest.TestCase):
	def setUp(self):
		from flask import Flask, Response, g, jsonify, request
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.system = RecordingSystem(root=Path(folder.name))
		self.app, self.g = Flask(__name__), g
		names = {"harbor_api_ai", "umbraco_ai_user", "umbraco_ai_folder", "umbraco_ai_why", "umbraco_ai_closed", "umbraco_ai_there", "umbraco_ai_remote", "via_response", "ai_given", "HARBOR_AI", "HARBOR_AI_WAIT",
				 "umbraco_ai_path", "umbraco_ai_files", "umbraco_ai_file", "UMBRACO_AI_SKIP", "UMBRACO_AI_SKIP_FILES", "harbor_changes_running", "history_skip"}
		tree = ast.parse((ROOT / "admin/app.py").read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names
				 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in names]
		for node in nodes:
			if isinstance(node, ast.FunctionDef):
				node.decorator_list = []
				# The one system of the test, in place of the server's own
				node.body = [part for part in node.body if not (isinstance(part, ast.ImportFrom) and part.module == "harbor.core.system" and part.names[0].name == "System")]
		self.cfg = {"user": "martin", "users": [{"id": "u_1", "username": "anna", "role": "admin", "version": 1},
												{"id": "u_2", "username": "bo", "role": "user", "web": True, "version": 1, "sites": {SITE: {"envs": ["main"], "actions": ["files"]}}}]}
		self.locked, self.managed, self.environment, self.asked = None, None, "Development", []

		self.web = Path(folder.name, "var/www").resolve()

		def refuse(status, message):
			raise ValueError(f"{status} {message}")

		def chat():
			self.asked.append((request.method, g.user["id"], dict(self.ns["ai_given"]()), g.ai_wait))
			return jsonify(ok=True)

		self.prods = {"production": {"PROD_FOLDER": "www.example.com"}, "iis": {"PROD_TARGET": "windows", "PROD_FOLDER": "x"}}
		self.status = {"harbor": True}
		self.ns = {"base64": base64, "json": json, "urllib": urllib, "Response": Response, "app": self.app, "parse_prod": lambda root, env: self.prods.get(env),
				   "remote_status": lambda site, env: self.status,
				   "os": os, "g": g, "request": request, "jsonify": jsonify, "access": access, "cfg": self.cfg, "System": lambda: self.system,
				   "error": lambda message, status=400: (jsonify(error=message), status), "audit": lambda message: None, "ADMIN_SITE": "admin.example.com",
				   "re": re, "Path": Path, "abort": refuse, "rel": lambda full: os.path.relpath(full, self.web), "MAX_EDIT_BYTES": 2000,
				   "editable_file": remote_files.editable_file, "contains_editable_files": remote_files.contains_editable_files, "sqlite_file": remote_files.sqlite_file,
				   "USER_HIDDEN_FOLDERS": ("scripts", ".vns-publish"), "USER_HIDDEN_FILES": ("vns-harbor.json", ".harbor-published"),
				   "api_ai_image": chat, "WEB_ROOT": str(self.web), "managed_by": lambda site: self.managed, "site_lock": lambda site: self.locked, "env_lock": lambda site, env: None,
				   "history_folders": lambda site: {"main": f"{self.web}/{SITE}", "staging": f"{self.web}/{SITE}/_staging"},
				   "environment_name": lambda site, env: self.environment, "api_ai_chat": chat, "api_ai_chats": chat}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "app.py", "exec"), self.ns)

	def call(self, method="GET", action="", key=ANNA, session="", body=None, query="", env="main"):
		with self.app.test_request_context("/api/harbor/v1/ai" + query, method=method, json=body, headers={"X-Harbor-Umbraco-User": key, "X-Harbor-Umbraco-Session": session}):
			self.g.harbor_site = (SITE, env)
			answer = self.ns["harbor_api_ai"](action)
			response, status = answer if isinstance(answer, tuple) else (answer, answer.status_code)
			return status, json.loads(response.get_data())

	def login(self, user="u_1", env="main"):
		ticket = ai.ticket(self.system, SITE, env, user, 1)
		return self.call("POST", "open", body={"ticket": ticket, "key": ANNA, "name": "Anna"}, env=env)

	def test_the_sites_token_alone_gives_nobody_ai(self):
		self.assertEqual(self.call(), (200, {"available": False}))
		ai.set_mode(self.system, SITE, "main", "harbor")
		self.assertEqual(self.call(), (200, {"available": False}))
		for method, action in (("GET", "chat"), ("POST", "chat"), ("DELETE", "chat"), ("GET", "chats"), ("POST", "chats"), ("DELETE", "chats")):
			self.assertEqual(self.call(method, action, body={"text": "Hi"} if method != "GET" else None)[0], 403)
		self.assertEqual(self.call("POST", "open", body={"ticket": "made up", "key": ANNA})[0], 403)
		self.assertEqual(self.call("GET", "open")[0], 405)
		self.assertEqual(self.call("GET", "account")[0], 404)
		self.assertEqual(self.asked, [])

	def test_a_login_from_harbor_chats_as_that_harbor_user_on_this_site_alone(self):
		ai.set_mode(self.system, SITE, "main", "harbor")
		ai.set_mode(self.system, SITE, "staging", "harbor")
		status, opened = self.login()
		self.assertEqual(status, 200)
		session = opened["session"]
		self.assertEqual(self.call(session=session)[1]["available"], True)
		# Another site, Solution AI or files of the server asked for: the site and folder are the token's own
		self.call("POST", "chat", session=session, body={"text": "Hi", "site": "other.example.com", "path": "other.example.com", "top": True, "refs": [{"path": "x"}]})
		self.assertEqual(self.asked[-1], ("POST", "u_1", {"text": "Hi", "refs": [{"path": f"{SITE}/x"}], "site": SITE}, 10))
		self.call("GET", "chat", session=session, query="?after=4&top=1")
		self.assertEqual(self.asked[-1][2], {"after": "4", "site": SITE})
		# An environment's: its own folder, and a session of its own
		self.assertEqual(self.call("GET", "chat", session=session, env="staging")[0], 403)
		own = self.login(env="staging")[1]["session"]
		self.call("GET", "chat", session=own, env="staging")
		self.assertEqual(self.asked[-1][2], {"site": SITE, "path": f"{SITE}/_staging"})
		# Another Umbraco user in the browser; logged out
		self.assertEqual(self.call("GET", "chat", key=BO, session=session)[0], 403)
		self.call("POST", "close", session=session)
		self.assertEqual(self.call("GET", "chat", session=session)[0], 403)

	def test_files_and_images_go_with_a_message_from_the_sites_own_folder_alone(self):
		"""Add a file and images, as in Harbor's chat: a path is always in the folder Harbor AI works in"""
		ai.set_mode(self.system, SITE, "main", "harbor")
		session = self.login()[1]["session"]
		root = self.web / SITE
		for name, text in {"Program.cs": "a", "_publish/vns-harbor.json": "{}", "_publish/Views/Home.cshtml": "one\ntwo", "_publish/App.dll": "x", "_publish/logs/a.txt": "x",
						   "_staging/Views/Home.cshtml": "x", "scripts/a.sh": "x"}.items():
			(root / name).parent.mkdir(parents=True, exist_ok=True)
			(root / name).write_text(text)
		(self.web / "other.example.com").mkdir()
		(self.web / "other.example.com/a.txt").write_text("x")
		self.assertTrue(self.call(session=session)[1]["images"] and self.call(session=session)[1]["files"])
		# Where the site runs first; its folder above it without the environments', scripts and build output
		status, said = self.call(action="files", session=session)
		self.assertEqual((said["path"], [item["name"] for item in said["items"]]), ("_publish", ["Views"]))
		self.assertEqual([item["name"] for item in self.call(action="files", session=session, query="?path=")[1]["items"]], ["_publish", "Program.cs"])
		self.assertEqual(self.call(action="file", session=session, query="?path=_publish/Views/Home.cshtml")[1], {"content": "one\ntwo"})
		for path in ("../other.example.com/a.txt", "_staging/Views/Home.cshtml", "scripts/a.sh", "_publish/vns-harbor.json", "/etc/passwd/../../../../etc/passwd"):
			with self.assertRaisesRegex(ValueError, "400", msg=path):
				self.call(action="file", session=session, query="?path=" + path)
			with self.assertRaisesRegex(ValueError, "400", msg=path):
				self.call("POST", "chat", session=session, body={"text": "x", "refs": [{"path": path}]})
		self.asked.clear()
		image = "a" * 64 + ".png"
		self.call("POST", "chat", session=session, body={"text": "x", "refs": [{"path": "_publish/Views/Home.cshtml", "from": 1, "to": 1}, {"image": image, "label": "Menu"}]})
		self.assertEqual(self.asked[0][2]["refs"], [{"path": f"{SITE}/_publish/Views/Home.cshtml", "from": 1, "to": 1}, {"image": image, "label": "Menu"}])
		# Not to another: the site's token alone
		self.assertEqual(self.call(action="files")[0], 403)
		self.assertEqual(self.call("POST", "image", body={"data": "x"})[0], 403)

	def test_the_harbor_user_is_asked_of_every_time(self):
		ai.set_mode(self.system, SITE, "main", "any")
		session = self.login()[1]["session"]
		anna = self.cfg["users"][0]
		# A new password in Harbor ends the session, and the link still stands
		ai.set_mode(self.system, SITE, "main", "harbor")
		anna["version"] = 2
		self.assertFalse(self.call(session=session)[1]["available"])
		anna["version"] = 1
		self.assertTrue(self.call(session=session)[1]["available"])
		# Disabled, or with no AI on the site any longer
		anna["disabled"] = True
		self.assertFalse(self.call(session=session)[1]["available"])
		ai.set_mode(self.system, SITE, "main", "any")
		self.assertFalse(self.call()[1]["available"])
		anna.pop("disabled")
		anna.update(role="user", web=True, sites={SITE: {"envs": ["main"], "actions": ["files"]}})
		self.assertFalse(self.call()[1]["available"])
		anna["sites"][SITE]["actions"] = ["ai"]
		self.assertTrue(self.call()[1]["available"])

	def test_also_in_production_but_not_on_a_locked_or_managed_site(self):
		"""Production was left out without a word: a site whose main site is Production had no choice in Backoffice login…"""
		ai.set_mode(self.system, SITE, "main", "any")
		self.login()
		self.assertTrue(self.call()[1]["available"])
		self.environment = "Production"
		self.assertTrue(self.call()[1]["available"])
		self.assertEqual(self.login()[0], 200)
		self.assertEqual(self.ns["umbraco_ai_why"](SITE, "main"), "")
		self.locked = {"by": "anna"}
		self.assertFalse(self.call()[1]["available"])
		self.assertEqual(self.login()[0], 403)
		self.assertIn("locked", self.ns["umbraco_ai_why"](SITE, "main"))
		self.locked, self.managed = None, {"host": "other.example.com"}
		self.assertFalse(self.call()[1]["available"])

	def there(self, answer=None):
		"""The environment's server: what its Harbor is asked, and its answer"""
		from harbor.environments import remote
		asked = []

		def ask(system, site, env, method, path, raw=None, client=None):
			asked.append((method, path, json.loads(base64.b64decode(raw["data"])) if raw else None))
			if isinstance(answer, Exception):
				raise answer
			body = {"ok": True} if answer is None else answer
			return {"status": 200, "type": "application/json", "data": base64.b64encode(json.dumps(body).encode()).decode(), "body": body}
		patch = mock.patch.object(remote, "ask", ask)
		patch.start()
		self.addCleanup(patch.stop)
		return asked

	def test_an_environment_on_another_server_is_asked_of_its_own_harbor(self):
		"""It was only for an environment here, though AI on one elsewhere worked in Harbor"""
		ai.set_mode(self.system, SITE, "production", "harbor")
		asked = self.there()
		self.assertEqual(self.call(env="production"), (200, {"available": False}))
		session = self.login(env="production")[1]["session"]
		self.assertTrue(self.call(session=session, env="production")[1]["available"])
		self.assertEqual(asked, [])
		image = "a" * 64 + ".png"
		sent = {"text": "Hi", "site": "other.example.com", "path": "other.example.com", "top": True, "refs": [{"path": "Views/Home.cshtml", "from": 1, "to": 2}, {"image": image}]}
		self.assertEqual(self.call("POST", "chat", session=session, body=sent, env="production"), (200, {"ok": True}))
		self.assertEqual(asked.pop(), ("POST", "/api/ai/chat", {"text": "Hi", "site": "www.example.com",
			"refs": [{"path": "www.example.com/Views/Home.cshtml", "from": 1, "to": 2}, {"image": image}]}))
		self.call("GET", "chat", session=session, query="?after=4&top=1&site=other.example.com", env="production")
		self.assertEqual(asked.pop()[1], "/api/ai/chat?after=4&site=www.example.com&wait=10")
		self.call("DELETE", "chats", session=session, body={"id": "7"}, env="production")
		self.assertEqual(asked.pop(), ("DELETE", "/api/ai/chats", {"id": "7", "site": "www.example.com"}))
		for path in ("../other.example.com/a.txt", "scripts/a.sh", "vns-harbor.json"):
			with self.assertRaisesRegex(ValueError, "400", msg=path):
				self.call(action="file", session=session, query="?path=" + path, env="production")
			with self.assertRaisesRegex(ValueError, "400", msg=path):
				self.call("POST", "chat", session=session, body={"text": "x", "refs": [{"path": path}]}, env="production")
		# Without their session nothing is asked there
		for action in ("chat", "chats", "files", "file", "image"):
			self.assertEqual(self.call(action=action, env="production")[0], 403)
		self.assertEqual(asked, [])
		# As root there: an administrator's alone
		self.cfg["users"][0].update(role="user", web=True, sites={SITE: {"envs": ["main", "production"], "actions": ["ai"]}})
		self.assertFalse(self.call(session=session, env="production")[1]["available"])

	def test_files_of_an_environment_on_another_server(self):
		ai.set_mode(self.system, SITE, "production", "harbor")
		session = self.login(env="production")[1]["session"]
		asked = self.there({"path": "www.example.com", "items": [
			{"name": "appsettings.json", "dir": False, "size": 3, "editable": True}, {"name": "App.dll", "dir": False, "size": 3, "editable": False},
			{"name": "vns-harbor.json", "dir": False, "size": 3, "editable": True}, {"name": "scripts", "dir": True, "has_editable_files": True},
			{"name": "Views", "dir": True, "has_editable_files": True}, {"name": "empty", "dir": True, "has_editable_files": False}]})
		status, said = self.call(action="files", session=session, env="production")
		self.assertEqual((status, said["path"], [item["name"] for item in said["items"]]), (200, "", ["Views", "appsettings.json"]))
		self.assertEqual(asked[0][:2], ("GET", "/api/fs/list?path=www.example.com"))

	def test_a_server_that_does_not_answer_is_not_told_of_to_the_site(self):
		from harbor.core.system import Stop
		ai.set_mode(self.system, SITE, "production", "harbor")
		session = self.login(env="production")[1]["session"]
		self.there(Stop("10.0.0.9 did not answer"))
		self.assertEqual(self.call("GET", "chat", session=session, env="production"), (502, {"error": "The environment's server did not answer."}))

	def test_why_it_cannot_be_turned_on_elsewhere(self):
		why = self.ns["umbraco_ai_why"]
		self.assertEqual(why(SITE, "production"), "")
		self.status = {"harbor": False}
		self.assertIn("does not run Harbor", why(SITE, "production"))
		self.status = {"remote_error": "x"}
		self.assertIn("did not answer", why(SITE, "production"))
		self.assertIn("Windows", why(SITE, "iis"))
		self.locked = {"by": "anna"}
		self.assertIn("locked", why(SITE, "production"))

	def test_a_link_has_a_ticket_only_where_it_is_on(self):
		source = (ROOT / "admin/app.py").read_text()
		body = source[source.index("def api_backoffice_login("):source.index("def _harbor_site(")]
		self.assertIn('if (umbraco_ai_folder(site, environment) or umbraco_ai_there(site, environment)) and access.can(me(), site, environment, "ai") else ""', body)
		self.assertLess(body.index("if managed_by(site):"), body.index("ai.ticket("))


class PackageAiTests(unittest.TestCase):
	def test_escape_leaves_the_files_wherever_the_focus_is(self):
		"""Only with the focus in the list, which the button that opened it lost as it was turned off"""
		source = (PLUGIN / "ai.js").read_text()
		self.assertIn('document.addEventListener("keydown", this.#escaped)', source)
		self.assertIn('document.removeEventListener("keydown", this.#escaped)', source)
		code = source[source.index("	#escaped = (event) => {"):]
		code = code[:code.index("\n	};\n") + 4].replace("#escaped", "escaped").replace("this.#back()", "this.back()")
		script = """
const assert = require("assert");
let left = 0;
class Tab { _pick = {}; _shown = null; back() { left++; } """ + code + """ }
const tab = new Tab();
const press = (key, ...path) => tab.escaped({ key, defaultPrevented: false, preventDefault() {}, composedPath: () => path.map((localName) => ({ localName })) });
press("Escape", "body"); assert.equal(left, 1);
press("Enter", "body"); press("Escape", "input", "umb-modal", "body"); assert.equal(left, 1);
tab._shown = {}; press("Escape", "body"); tab._shown = null; tab._pick = null; press("Escape", "body"); assert.equal(left, 1);
"""
		result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)

	def test_without_claude_there_is_no_field_to_write_in(self):
		"""The chat was shown with a field and suggestions that could not be used, under a line about signing in"""
		source = (PLUGIN / "ai.js").read_text()
		chat = source[source.index("	#chat() {"):]
		self.assertLess(chat.index("return this.#notReady()"), chat.index("<textarea"))
		card = source[source.index("	#notReady() {"):source.index("	#chat() {")]
		for unwanted in ("<textarea", "suggest"):
			self.assertNotIn(unwanted, card)
		for language in ("en", "da"):
			text = (PLUGIN / f"lang/{language}.js").read_text()
			for key in ("signedOutTitle", "signedOutText", "missingTitle", "missingText", "checkAgain"):
				self.assertIn(f"ai_{key}:", text)

	def test_the_message_field_has_the_focus_when_the_tab_is_opened(self):
		"""One had to click in it first. Not out of a field someone is in, nor on a touch screen (the keyboard covers the chat)"""
		source = (PLUGIN / "ai.js").read_text()
		code = source[source.index("	#arrive() {"):]
		code = code[:code.index("\n	}\n") + 4].replace("#arrive()", "arrive()")
		script = """
const assert = require("assert");
let coarse = false, given = 0, at = null;
const input = { disabled: false, value: "draft", focus: () => given++, setSelectionRange: (from) => { at = from; } };
globalThis.matchMedia = () => ({ matches: coarse });
globalThis.document = { activeElement: { matches: () => false } };
class Tab { constructor() { this._arrived = true; this.renderRoot = { querySelector: () => input }; } """ + code + """ }
let tab = new Tab(); input.disabled = true; tab.arrive();
assert.ok(tab._arrived && !given, "not ready yet: when it is");
input.disabled = false; tab.arrive();
assert.deepStrictEqual([given, at, tab._arrived], [1, 5, false]);
document.activeElement = { shadowRoot: { activeElement: { matches: () => true } } }; new Tab().arrive();
document.activeElement = null; coarse = true; new Tab().arrive();
assert.strictEqual(given, 1);
"""
		result = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertIn("this._arrived = true;", source[source.index("	connectedCallback() {"):source.index("	disconnectedCallback() {")])

	def test_copy_is_in_the_middle_of_a_single_line(self):
		"""At the top of its box it stood too high beside the one line"""
		self.assertIn('<div class="code ${block.text.includes("\\n") ? "" : "one"}">', (PLUGIN / "ai.js").read_text())
		self.assertIn(".code.one .copy { top: 0; bottom: 0; margin-block: auto; }", (PLUGIN / "ai.js").read_text())
		self.assertIn('text.includes("\\n") ? "ai-code" : "ai-code one"', (ROOT / "admin/static/app.js").read_text())
		self.assertIn(".ai-code.one .ai-copy { top: 0; bottom: 0; height: fit-content; margin-block: auto; }", (ROOT / "admin/static/style.css").read_text())

	def test_the_tab_is_always_at_the_right_of_harbor_sync(self):
		manifest = json.loads((PLUGIN / "umbraco-package.json").read_text())
		by_alias = {item["alias"]: item for item in manifest["extensions"]}
		sync, tab = by_alias["VNS.Harbor.Dashboard"], by_alias["VNS.Harbor.Ai"]
		# Umbraco sorts by weight, the heaviest first: nothing fits between the two
		self.assertEqual(tab["weight"], sync["weight"] - 1)
		self.assertIn({"alias": "Umb.Condition.SectionAlias", "match": "Umb.Section.Content"}, tab["conditions"])
		# Only for the one it is for
		self.assertIn({"alias": "VNS.Harbor.Condition.Ai"}, tab["conditions"])
		condition = (PLUGIN / "ai-condition.js").read_text()
		self.assertIn("this.permitted = Boolean(state.available);", condition)
		self.assertNotIn("localStorage", condition)

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_the_tab_never_shows_for_a_moment_to_another_user(self):
		"""Another user logged in in the same browser tab saw Harbor AI blink: that it had been shown was kept, not to whom"""
		source = re.sub(r"^import .*$|^export \{.*$", "", (PLUGIN / "ai-condition.js").read_text(), flags=re.M).replace("export class", "class")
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
const open = async (who, said) => {
	user = who; answer = said; seen = [];
	new VnsHarborAiCondition();
	await new Promise((resolve) => setTimeout(resolve, 5));
	return seen;
};
(async () => console.log(JSON.stringify([
	await open("anna", { available: true }), await open("anna", { available: true }), await open("bo", { available: false }),
	await open("anna", { available: true }), await open("anna", { available: false, reachable: false }), await open("bo", { available: false, reachable: false }),
])))();"""
		first, again, other, back, away, other_away = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertTrue(first[-1])
		self.assertEqual(again, [False, True, True], "there before Harbor answers")
		for seen in (other, other_away):
			self.assertNotIn(True, seen)
		self.assertTrue(back[-1])
		self.assertTrue(away[-1])

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_stop_is_asked_again_while_the_site_restarts(self):
		"""Claude publishing the site restarts it: Stop said "Claude was not stopped" while it was away, and stopped it
		only when clicked again. It is asked again until the site answers; only a refusal, or a long silence, is said"""
		source = re.sub(r"^import .*$", "", (PLUGIN / "ai.js").read_text(), flags=re.M).replace("export default class", "class").replace("export function", "function")
		source = source.replace("const RETRY = 4000;", "const RETRY = 5;").replace("const STOP_PATIENCE = 120000;", "let STOP_PATIENCE = 2000;")
		self.assertIn("let STOP_PATIENCE", source)
		script = r"""
const sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const removeEventListener = () => {};
const document = { addEventListener() {}, removeEventListener() {}, visibilityState: "visible" };
const UMB_AUTH_CONTEXT = "auth", UMB_CURRENT_USER_CONTEXT = "user", UMB_NOTIFICATION_CONTEXT = "notes", nothing = "";
const html = () => ({}), css = () => "";
let said = [], deletes = 0, answer = () => ({ ok: true, status: 200 });
class LitElement {
	localize = { term: (key) => key };
	consumeContext(context, take) { take(context === "auth" ? { getLatestToken: async () => "t" } : context === "user" ? { unique: "anna" } : { peek: (kind, { data }) => said.push(data.headline) }); }
	observe(value, take) { take(value); }
	renderRoot = { querySelector() {} };
	updateComplete = Promise.resolve();
	requestUpdate() {}
}
const UmbElementMixin = (base) => base;
const customElements = { get() {}, define() {} };
const fetch = async (url, options = {}) => {
	if (options.method === "DELETE") {
		deletes += 1;
		const found = answer(deletes);
		if (found === "away") throw new TypeError("fetch failed");
		return { ok: found.ok, status: found.status, json: async () => ({}) };
	}
	return { ok: true, status: 200, json: async () => ({ events: [], busy: false, chats: [] }) };
};
""" + source + r"""
(async () => {
	const result = {};
	const tab = new VnsHarborAi();
	tab._state = { available: true };
	// Away twice (the site restarting), then answered: stopped, nothing said
	answer = (n) => n <= 2 ? "away" : { ok: true, status: 200 };
	await tab.stopForTest();
	result.away = { deletes, said: [...said], stopping: tab._stopping };
	// Refused: said at once, asked once
	deletes = 0; said = [];
	answer = () => ({ ok: false, status: 403 });
	await tab.stopForTest();
	result.refused = { deletes, said: [...said] };
	// Away for longer than STOP_PATIENCE: said then
	deletes = 0; said = []; STOP_PATIENCE = 30;
	answer = () => "away";
	await tab.stopForTest();
	result.gone = { said: [...said], more: deletes > 1 };
	console.log(JSON.stringify(result));
})();"""
		# The private #stop is reached through a method put in the class for the test alone
		script = script.replace("	async #stop() {", "	stopForTest() { return this.#stop(); }\n	async #stop() {", 1)
		done = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(done.returncode, 0, done.stderr[-2000:])
		result = json.loads(done.stdout)
		self.assertEqual(result["away"], {"deletes": 3, "said": [], "stopping": False})
		self.assertEqual(result["refused"], {"deletes": 1, "said": ["vnsHarbor_ai_notStopped"]})
		self.assertEqual(result["gone"], {"said": ["vnsHarbor_ai_notStopped"], "more": True})
		# The button waits meanwhile, and is not clicked twice
		self.assertIn('.state=${this._stopping ? "waiting" : undefined} ?disabled=${this._stopping} @click=${() => this.#stop()}', source)

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_what_is_written_is_there_when_the_tab_is_opened_again(self):
		"""Settings opened and Content again: Umbraco makes the tab anew, and the message being written was gone"""
		source = re.sub(r"^import .*$", "", (PLUGIN / "ai.js").read_text(), flags=re.M).replace("export default class", "class").replace("export function", "function")
		script = r"""
const kept = new Map();
const sessionStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value), removeItem: (key) => kept.delete(key) };
const removeEventListener = () => {};
const document = { addEventListener() {}, removeEventListener() {}, visibilityState: "visible" };
const UMB_AUTH_CONTEXT = "auth", UMB_CURRENT_USER_CONTEXT = "user", UMB_NOTIFICATION_CONTEXT = "notes", nothing = "";
// What is in the page is found by its event: the functions given to html, by the attribute before them
const html = (strings, ...values) => ({ strings, values });
const css = () => "";
const handler = (part, name) => {
	if (Array.isArray(part)) return part.map((each) => handler(each, name)).find(Boolean);
	if (!part?.strings) return undefined;
	const at = part.strings.findIndex((text) => text.endsWith(name + "="));
	return at >= 0 ? part.values[at] : part.values.map((each) => handler(each, name)).find(Boolean);
};
class FileReader { readAsDataURL() { this.result = "data:image/png;base64,AAAA"; this.onload(); } }
let user = "", refs = [], sent = [], sending = async () => ({ ok: true, status: 200, json: async () => ({}) });
class LitElement {
	localize = { term: (key) => key };
	connectedCallback() { this.isConnected = true; }
	disconnectedCallback() { this.isConnected = false; }
	consumeContext(context, take) { take(context === "auth" ? { getLatestToken: async () => "t" } : context === "user" ? { unique: user } : { peek() {} }); }
	observe(value, take) { take(undefined); take(value); }
	renderRoot = { querySelector() {} };
	updateComplete = Promise.resolve();
	requestUpdate() {}
}
const UmbElementMixin = (base) => base;
const customElements = { get() {}, define() {} };
const fetch = async (url, options) => {
	if (options.method === "POST") { const body = JSON.parse(options.body); sent.push(body.text); refs.push(body.refs); return sending(); }
	return { ok: true, status: 200, json: async () => ({ available: true, images: true, installed: true, signed_in: true, events: [], busy: false, chats: [] }) };
};
""" + source + r"""
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
const open = async (who) => {
	user = who;
	const tab = new VnsHarborAi();
	tab.connectedCallback();
	await settle();
	return tab;
};
const write = (tab, text) => handler(tab.render(), "@input")({ target: { value: text } });
const send = (tab) => handler(tab.render(), "@keydown").call(tab, { key: "Enter", preventDefault() {} });
(async () => {
	const said = {};
	let tab = await open("anna");
	write(tab, "Can you make");
	tab.disconnectedCallback();
	said.back = (await open("anna"))._text;
	said.other = (await open("bo"))._text;
	said.afterOther = (await open("anna"))._text;
	tab = await open("anna");
	write(tab, "Make a page");
	send(tab);
	said.underWay = (await open("anna"))._text;
	await settle();
	said.sent = [tab._text, (await open("anna"))._text];
	sending = async () => ({ ok: false, status: 500, json: async () => ({}) });
	write(tab, "Again");
	send(tab);
	await settle();
	said.failed = [tab._text, (await open("anna"))._text];
	write(tab, "");
	said.emptied = (await open("anna"))._text;
	// An image chosen goes along, and is still there after a visit elsewhere
	sending = async () => ({ ok: true, status: 200, json: async () => ({ image: "b.png" }) });
	const choose = (tab) => handler(tab.render(), "@paste").call(tab, { preventDefault() {}, clipboardData: { files: [{ type: "image/png", name: "image.png", size: 5 }] } });
	choose(tab);
	await settle();
	tab = await open("anna");
	said.image = tab._refs;
	sent.length = 1;
	write(tab, "Like this");
	send(tab);
	await settle();
	said.refs = [refs.at(-1), tab._refs, (await open("anna"))._refs];
	said.messages = sent.filter(Boolean);
	console.log(JSON.stringify(said));
})();"""
		done = subprocess.run(["node", "-e", script], capture_output=True, text=True)
		self.assertEqual(done.returncode, 0, done.stderr[-2000:])
		said = json.loads(done.stdout)
		self.assertEqual(said["back"], "Can you make")
		self.assertEqual([said["other"], said["afterOther"]], ["", ""], "never another user's, and gone once one was there")
		self.assertEqual([said["underWay"], said["sent"]], ["", ["", ""]], "sent: not there to be sent again")
		self.assertEqual(said["failed"], ["Again", "Again"])
		self.assertEqual(said["emptied"], "")
		self.assertEqual(said["messages"], ["Make a page", "Like this"])
		image = {"image": "b.png", "label": "vnsHarbor_ai_pasted"}
		self.assertEqual(said["image"], [image])
		self.assertEqual(said["refs"], [[image], [], []], "sent with the message, and gone from the field")

	def test_a_code_block_has_a_copy_button(self):
		source = (PLUGIN / "ai.js").read_text()
		self.assertIn("@click=${(event) => this.#copy(event.currentTarget, block.text)}", source)
		self.assertIn("await navigator.clipboard.writeText(text);", source)
		# Outside the part that scrolls sideways, so it stays in its corner
		self.assertIn('</pre><button type="button" class="copy"', source)

	def test_the_session_is_the_browsers_and_no_scripts(self):
		code = (ROOT / "nuget/HarborAi.cs").read_text()
		self.assertIn('HttpOnly = true, Secure = context.Request.IsHttps, SameSite = SameSiteMode.Strict, Path = "/umbraco"', code)
		self.assertIn("builder.AddNotificationAsyncHandler<UserLogoutSuccessNotification, HarborAiLogout>();", (ROOT / "nuget/HarborComposer.cs").read_text())
		login = (ROOT / "nuget/LoginController.cs").read_text()
		self.assertLess(login.index("SignInAsync("), login.index("HarborAi.Open("))
		# Another user logged in before: the backoffice went on as them, with their tokens or another tab's session
		self.assertIn('["umbAccessToken", "umbRefreshToken"]', login)
		self.assertIn("return ForgetTokens() ? Handover(target) : Redirect(target);", login)
		handover = (PLUGIN / "login.js").read_text()
		self.assertLess(handover.index('new BroadcastChannel("umb:auth")'), handover.index("location.replace(to)"))
		self.assertIn('{ type: "sessionCleared" }', handover)
		# Nothing of the session is given to the page or the log
		self.assertNotIn("{Session}", code)

	def test_every_word_is_in_both_languages(self):
		keys = [set(re.findall(r"^\t\t(ai_\w+):", (PLUGIN / f"lang/{lang}.js").read_text(), re.M)) for lang in ("da", "en")]
		self.assertEqual(*keys)
		used = set(re.findall(r'#t\("(\w+)"', (PLUGIN / "ai.js").read_text()))
		self.assertEqual({"ai_" + key for key in used} - keys[0], {"ai_suggest"})

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_what_was_said_as_it_is_shown(self):
		source = (PLUGIN / "ai.js").read_text()
		pure = source[source.index("export function blocksOf("):source.index("export default class")].replace("export function", "function")
		script = pure + r"""
console.log(JSON.stringify([
	blocksOf("**Done:**\n- one\n- two\n  more\n\n# Next\nRun `x`\n```sh\na\n\nb\n```\nEnd"),
	piecesOf("See `a` and **b** at https://example.com/x. Not <b> or [bad](javascript:alert(1))"),
	rowsOf([{kind:"user",seq:1,text:"Hi"},{kind:"tool",seq:2,name:"Read",detail:"a"},{kind:"tool_error",seq:3,text:"no"},{kind:"tool",seq:4,name:"Bash",detail:"b"},
		{kind:"text",seq:5,text:"Ok"},{kind:"tool",seq:6,name:"Bash"},{kind:"done",seq:7,error:""},{kind:"ended",seq:8,error:"",stopped:true},{kind:"ended",seq:9,error:"Cut off"}]),
]));"""
		blocks, pieces, rows = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(blocks, [{"type": "p", "lines": ["**Done:**"]}, {"type": "ul", "items": ["one", "two more"]}, {"type": "h", "text": "Next"},
			{"type": "p", "lines": ["Run `x`"]}, {"type": "pre", "text": "a\n\nb"}, {"type": "p", "lines": ["End"]}])
		self.assertEqual([piece for piece in pieces if piece["type"] != "text"], [{"type": "code", "text": "a"}, {"type": "strong", "text": "b"},
			{"type": "a", "text": "https://example.com/x", "href": "https://example.com/x"}])
		self.assertEqual([row["type"] for row in rows], ["user", "steps", "text", "steps", "stopped", "error"])
		self.assertEqual([(step["name"], step["problem"]) for step in rows[1]["steps"]], [("Read", "no"), ("Bash", "")])


if __name__ == "__main__":
	unittest.main()
