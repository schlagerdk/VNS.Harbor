"""Changes and AI on an environment on another server: Harbor there opens them, asked through this one over the
environment's own SSH (/api/via/<site>@<target>/...), and only the environment's own site's"""
import ast
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "admin/app.py"
sys.path.insert(0, str(ROOT))


def lifted(*names, **namespace):
	tree = ast.parse(APP.read_text())
	nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names
			 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in names]
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "app", "exec"), namespace)
	return namespace


class EnvViaTests(unittest.TestCase):
	def setUp(self):
		self.allows = lifted("env_via_allows", "ENV_VIA_CHANGES", "ENV_VIA_BLOCKING", "ENV_VIA_AI", "ENV_VIA_FS", "ENV_VIA_HISTORY", "ENV_VIA_HISTORY_CLEAR",
		                     "ENV_VIA_HISTORY_FILES", "ENV_VIA_HISTORY_CLEAR_FILES", "ENV_VIA_HISTORY_EXCLUDES", re=re)["env_via_allows"]

	def test_its_own_sites_changes_ai_and_files_go_on(self):
		folder = "shop.example.com"
		self.assertTrue(self.allows(folder, "GET", "/api/sites/shop.example.com/changes?env=main", {}))
		self.assertTrue(self.allows(folder, "GET", "/api/sites/shop.example.com/changes/versions?env=main&path=a.css", {}))
		self.assertTrue(self.allows(folder, "POST", "/api/sites/shop.example.com/changes/rollback", {}))
		self.assertTrue(self.allows(folder, "POST", "/api/ai/chat", {"site": folder, "path": ""}))
		self.assertTrue(self.allows(folder, "GET", "/api/ai/chat?site=shop.example.com&after=3", {"site": folder}))
		self.assertTrue(self.allows(folder, "GET", "/api/ai/image?image=x", {}))
		self.assertTrue(self.allows(folder, "GET", "/api/fs/read?path=shop.example.com/Views/a.cshtml", {"path": "shop.example.com/Views/a.cshtml"}))

	def test_its_changes_turned_on_or_off_there_and_no_other_sites(self):
		"""Settings, Changes: a remote environment had no On | Off, as its history is kept by Harbor on its server"""
		folder = "shop.example.com"
		self.assertTrue(self.allows(folder, "GET", "/api/history-sites?site=shop.example.com", {"site": folder}))
		self.assertTrue(self.allows(folder, "PUT", "/api/history-sites?site=shop.example.com", {"site": folder, "on": False}))
		# Every site there, another one, or a folder of it the query did not name
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites", {}))
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites?site=other.example.com", {"site": "other.example.com"}))
		self.assertFalse(self.allows(folder, "PUT", "/api/history-sites?site=shop.example.com", {"site": "other.example.com", "on": False}))
		self.assertFalse(self.allows(folder, "PUT", "/api/history-sites?site=shop.example.com", {"site": folder, "env": "staging", "on": False}))
		# Its history cleared there: its own site alone
		self.assertTrue(self.allows(folder, "POST", "/api/history-sites/clear?site=shop.example.com", {"site": folder}))
		self.assertFalse(self.allows(folder, "POST", "/api/history-sites/clear?site=shop.example.com", {"site": "other.example.com"}))
		self.assertFalse(self.allows(folder, "POST", "/api/history-sites/clear", {"site": folder}))
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites/clear?site=shop.example.com", {"site": folder}))
		# Clear history… on chosen files there: the files of its own site's history, and those cleared
		self.assertTrue(self.allows(folder, "GET", "/api/history-sites/files?site=shop.example.com", {"site": folder}))
		self.assertTrue(self.allows(folder, "GET", "/api/history-sites/files?site=shop.example.com&env=main", {"site": folder, "env": "main"}))
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites/files?site=shop.example.com&env=staging", {"site": folder}))
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites/files?site=other.example.com", {"site": "other.example.com"}))
		self.assertTrue(self.allows(folder, "POST", "/api/history-sites/clear-files?site=shop.example.com", {"site": folder, "paths": ["a.css"]}))
		self.assertFalse(self.allows(folder, "POST", "/api/history-sites/clear-files?site=shop.example.com", {"site": "other.example.com", "paths": ["a.css"]}))
		self.assertFalse(self.allows(folder, "POST", "/api/history-sites/clear-files?site=shop.example.com", {"site": folder, "env": "staging", "paths": ["a.css"]}))
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites/clear-files?site=shop.example.com", {"site": folder}))
		# What its own site leaves out there: read and set for it alone
		self.assertTrue(self.allows(folder, "GET", "/api/history-sites/excludes?site=shop.example.com", {"site": folder}))
		self.assertTrue(self.allows(folder, "PUT", "/api/history-sites/excludes?site=shop.example.com", {"site": folder, "excludes": ["wwwroot/uploads/"]}))
		self.assertFalse(self.allows(folder, "PUT", "/api/history-sites/excludes?site=shop.example.com", {"site": "other.example.com", "excludes": []}))
		self.assertFalse(self.allows(folder, "GET", "/api/history-sites/excludes?site=other.example.com", {"site": "other.example.com"}))
		self.assertFalse(self.allows(folder, "POST", "/api/history-sites/excludes?site=shop.example.com", {"site": folder}))

	def test_its_blocking_there_and_no_other_sites(self):
		"""An environment on another server had no Blocking… on its card: its rules are its own site's there"""
		folder = "shop.example.com"
		for method in ("GET", "PUT"):
			self.assertTrue(self.allows(folder, method, "/api/sites/shop.example.com/blocking", {}))
			self.assertFalse(self.allows(folder, method, "/api/sites/other.example.com/blocking", {}))
			self.assertFalse(self.allows(folder, method, "/api/sites/shop.example.com/blocking?target=staging", {}))
		self.assertFalse(self.allows(folder, "DELETE", "/api/sites/shop.example.com/blocking", {}))
		js = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('env.mode === "remote" && currentUser.admin && env.harbor && env.folder && env.blocking !== undefined', js)
		self.assertIn("viaPath(envVia(site, env), `/api/sites/${encodeURIComponent(env.folder)}/blocking`)", js)

	def test_its_blocking_is_counted_in_its_status(self):
		"""The badge on its card: counted there as blocking_summary counts a site's here"""
		from harbor.environments import remote
		code = remote.STATUS[remote.STATUS.index("blocking = None"):remote.STATUS.index("print(json.dumps({")]
		with tempfile.TemporaryDirectory() as gate:
			for rules, wanted in ((None, None), ({"mode": "everywhere", "allow": ["203.0.113.7"]}, None),
			                      ({"mode": "only", "only": ["203.0.113.7", "203.0.113.8"]}, {"only": 2}),
			                      ({"mode": "everywhere", "continents": ["AS"], "exempt": ["JP"], "block": [{"address": "198.51.100.7"}]},
			                       {"countries": 0, "continents": 1, "block": 1, "allow": 0, "exempt": 1})):
				if rules is not None:
					Path(gate, "shop.example.com.json").write_text(json.dumps(rules))
				found = {"json": json, "Path": Path, "site": "shop.example.com"}
				exec(code.replace("/var/lib/harbor/gate", gate), found)
				self.assertEqual(found["blocking"], wanted)

	def test_nothing_else_on_its_server(self):
		folder = "shop.example.com"
		# Another site there, Solution AI, the rest of its API, files outside its folder
		self.assertFalse(self.allows(folder, "GET", "/api/sites/other.example.com/changes?env=main", {}))
		self.assertFalse(self.allows(folder, "POST", "/api/ai/chat", {"site": "other.example.com"}))
		self.assertFalse(self.allows(folder, "POST", "/api/ai/chat", {"site": folder, "top": True}))
		self.assertFalse(self.allows(folder, "GET", "/api/ai/chat?top=1", {"top": "1"}))
		self.assertFalse(self.allows(folder, "GET", "/api/users", {}))
		self.assertFalse(self.allows(folder, "POST", "/api/term", {"kind": "server_shell"}))
		self.assertFalse(self.allows(folder, "DELETE", "/api/sites/shop.example.com", {}))
		self.assertFalse(self.allows(folder, "GET", "/api/fs/read?path=shop.example.com/../other", {"path": "shop.example.com/../other"}))
		self.assertFalse(self.allows(folder, "GET", "/api/fs/read?path=shop.example.community/a", {"path": "shop.example.community/a"}))
		self.assertFalse(self.allows(folder, "POST", "/api/fs/write?path=shop.example.com/a", {"path": "shop.example.com/a"}))

	def test_api_via_sends_an_environment_to_env_via_as_an_administrators(self):
		source = APP.read_text()
		self.assertIn('    if "@" in server:\n        return env_via(server, rest)', source)
		body = source[source.index("def env_via(ref, rest):"):source.index("def via_response(answer):")]
		self.assertIn("require_admin()", body)
		self.assertIn("env_via_allows(", body)
		# Accept or Roll back there: the count kept with its status is read anew (it said 1 after the file was accepted)
		self.assertIn("REMOTE_STATUS.pop(remote_key(name, target or \"prod\"), None)", body)
		js = (ROOT / "admin/static/app.js").read_text()
		# Its buttons (the card's and Settings, Changes') with the count the list now says, a remote one's by how it is reached
		self.assertIn("if (!view.since) changesRecount(view);", js)
		self.assertIn("button === view.env.button\n\t|| (button.dataset.via ? button.dataset.via === view.server", js)

	def test_its_server_is_asked_over_the_environments_ssh(self):
		from harbor.environments import remote
		ran = []
		environment = types.SimpleNamespace(IP="10.0.0.9")

		def remote_exec(system, env, command, input=None, check=True, capture=False):
			ran.append((command, input))
			return types.SimpleNamespace(ok=True, stdout=json.dumps({"status": 200, "body": {"files": []}}), stderr="")
		with mock.patch.object(remote, "remote_environment", return_value=(None, environment)), \
				mock.patch.object(remote.settings, "remote_exec", side_effect=remote_exec):
			answer = remote.ask(object(), "shop.example.com", "prod", "POST", "/api/ai/chat", raw={"type": "application/json", "data": "e30="})
		self.assertEqual(answer["status"], 200)
		self.assertEqual(ran[0][0], "python3 /opt/harbor/current/bin/harbor master call POST /api/ai/chat --raw")
		self.assertEqual(json.loads(ran[0][1])["data"], "e30=")
		self.assertIn('"harbor": Path("/opt/harbor/current/lib/site_history.py").is_file()', remote.STATUS)
		# Its count comes with its status, asked in the background: no call of its own for each card drawn
		self.assertIn('"changes": changed,', remote.STATUS)
		# Its button says History where nothing changed but earlier versions are kept
		self.assertIn('"kept": kept,', remote.STATUS)
		self.assertIn("changed = len(history.changes(folder))", remote.STATUS)

	def test_a_remote_environment_has_changes_and_ask_ai_where_harbor_runs_there(self):
		js = (ROOT / "admin/static/app.js").read_text()
		block = js[js.index('	} else if (env.mode === "remote") {'):js.index('	} else if (env.mode !== "windows") {')]
		self.assertIn("currentUser.admin && env.harbor && env.folder", block)
		self.assertIn("const server = envVia(site, env);", block)
		self.assertIn('addWork("Changes", () => openChanges(there, its, server)', block)
		self.assertIn('addWork("Ask AI", () => openAi(there, its, server)', block)
		self.assertIn("queueMicrotask(() => changesSaid(changes, env.changes || 0, env.kept > 0));", block)

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_a_members_site_reaches_its_environments_server_through_the_member(self):
		"""On Harbor Master, test.poda.dk on test-01 opened its production's Changes with /api/via/test.poda.dk@production-2/…
		on the master, which has no such site ("Unknown site"): it goes through test-01, which has it"""
		js = (ROOT / "admin/static/app.js").read_text()
		code = js[js.index("const viaPath = "):js.index("function apiPath(")]
		harness = """
let serverContext = "";
const check = (got, wanted) => { if (got !== wanted) throw new Error(got + " != " + wanted); };
const env = { target: "production-2" };
check(viaPath(envVia({ name: "test.poda.dk", harbor_server: "test-01" }, env), "/api/sites/poda.dk/changes?env=main"),
	"/api/via/test-01/via/test.poda.dk%40production-2/sites/poda.dk/changes?env=main");
check(viaPath(envVia({ name: "test.poda.dk" }, env), "/api/sites/poda.dk/changes"), "/api/via/test.poda.dk%40production-2/sites/poda.dk/changes");
serverContext = "test-01";
check(viaPath(envVia({ name: "shop.dk" }, {}), "/api/ai/chats"), "/api/via/test-01/via/shop.dk%40prod/ai/chats");
check(viaPath("sql-02", "/api/attention"), "/api/via/sql-02/attention");
"""
		result = subprocess.run(["node", "-e", code + harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
	unittest.main()
