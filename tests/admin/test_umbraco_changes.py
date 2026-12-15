"""Harbor Changes in Umbraco's Settings section: the package asks Harbor for the site's own changes with its token, and
Accept or Roll back of one file says who did it in Umbraco; only users with access to Settings may"""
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
import site_history  # noqa: E402

PLUGIN = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"


def lifted(names, **namespace):
	tree = ast.parse((ROOT / "admin/app.py").read_text())
	nodes = [node for node in tree.body if (isinstance(node, ast.FunctionDef) and node.name in names)
			 or (isinstance(node, ast.Assign) and any(getattr(target, "id", "") in ("HARBOR_CHANGES", "UMBRACO_EDITS") for target in node.targets))]
	for node in nodes:
		if isinstance(node, ast.FunctionDef):
			node.decorator_list = []
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "app.py", "exec"), namespace)
	return namespace


@unittest.skipUnless(shutil.which("git"), "Needs git")
class HarborApiChangesTests(unittest.TestCase):
	def setUp(self):
		from flask import Flask, Response, g, jsonify, request
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		old = site_history.HISTORY, site_history.SETTINGS
		site_history.HISTORY = os.path.join(self.tmp.name, "history")
		site_history.SETTINGS = os.path.join(self.tmp.name, "history.json")
		self.addCleanup(lambda: (setattr(site_history, "HISTORY", old[0]), setattr(site_history, "SETTINGS", old[1])))
		self.web = Path(self.tmp.name, "www")
		self.site = self.web / "shop.example.com"
		(self.site / "Views").mkdir(parents=True)
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Hello</h1>\n")
		site_history.ensure(self.site)
		self.app = Flask(__name__)
		self.g = g
		self.audits = []
		self.remote = {}
		self.ns = lifted({"harbor_api_changes", "harbor_changes_here", "harbor_changes_running", "via_response"}, os=os, json=json, re=re, base64=base64,
						 urllib=urllib, subprocess=subprocess, g=g, request=request, jsonify=jsonify, Response=Response,
						 site_history=site_history, WEB_ROOT=str(self.web), ADMIN_SITE="admin.example.com",
						 error=lambda message, status=400: (jsonify(error=message), status), audit=self.audits.append,
						 history_folders=lambda site: self.folders, history_ready=lambda site, folder: site_history.ensure(folder),
						 parse_prod=lambda root, target: self.prod, REMOTE_STATUS=self.remote, remote_key=lambda site, target: (site, target))
		self.folders = {"main": str(self.site)}
		self.prod = None

	def call(self, method, action="", query="", body=None, site=("shop.example.com", "main")):
		with self.app.test_request_context(f"/api/harbor/v1/changes{'/' + action if action else ''}{query}", method=method, json=body):
			self.g.harbor_site = site
			answer = self.ns["harbor_api_changes"](action)
			response, status = answer if isinstance(answer, tuple) else (answer, answer.status_code)
			return status, json.loads(response.get_data())

	def test_the_site_sees_its_changes_and_accepts_or_rolls_back_a_file_by_whom(self):
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Changed</h1>\n")
		status, found = self.call("GET")
		self.assertEqual(status, 200)
		self.assertEqual([item["path"] for item in found["files"]], ["Views/Home.cshtml"])
		# Where its folder is on the server is not the site's to know
		self.assertNotIn("folder", found)
		# Since when it is listed, said while something changed
		self.assertIn("base", found)
		start = found["since"]
		status, versions = self.call("GET", "versions", "?path=Views/Home.cshtml")
		self.assertEqual(versions["versions"][0]["said"], "Now")
		status, diff = self.call("GET", "file", f"?path=Views/Home.cshtml&since={start}")
		self.assertEqual((diff["before"], diff["after"]), ("<h1>Hello</h1>\n", "<h1>Changed</h1>\n"))
		# Rolled back in Umbraco: what it held kept first, said as by that user
		status, done = self.call("POST", "rollback", body={"path": "Views/Home.cshtml", "since": start, "who": "Jane Doe"})
		self.assertEqual((status, done["done"]), (200, "restored"))
		self.assertEqual((self.site / "Views" / "Home.cshtml").read_text(), "<h1>Hello</h1>\n")
		self.assertEqual(site_history.snapshots(self.site)[0]["said"], "Before a rollback by Jane Doe (Umbraco)")
		self.assertIn("(in Umbraco by Jane Doe (Umbraco))", self.audits[-1])
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Again</h1>\n")
		status, _ = self.call("POST", "accept", body={"path": "Views/Home.cshtml", "who": "Jane Doe"})
		self.assertEqual(status, 200)
		self.assertEqual(self.call("GET")[1]["files"], [])
		self.assertEqual(site_history.snapshots(self.site)[0]["said"], "A file accepted by Jane Doe (Umbraco)")

	def test_no_changes_says_no_since_when(self):
		"""No changes in Umbraco said "Listed from: History started, …" under it: with nothing listed there is no base,
		here or from an environment's server (1.0.313)"""
		status, found = self.call("GET")
		self.assertEqual((status, found["files"]), (200, []))
		self.assertNotIn("base", found)
		self.folders = {}
		self.prod = {"PROD_FOLDER": "www.shop.example.com"}

		def ask(system, site, target, method, path, raw=None):
			body = {"files": [], "since": "abc", "base": {"said": "History started", "at": 1}}
			return {"status": 200, "type": "application/json", "data": base64.b64encode(json.dumps(body).encode()).decode()}

		with mock.patch("harbor.environments.remote.ask", ask):
			status, found = self.call("GET", site=("shop.example.com", "prod"))
		self.assertEqual((status, found), (200, {"files": [], "since": "abc"}))

	def test_a_main_site_built_here_shows_its_files_as_it_runs(self):
		"""A main site's history is of its project folder, and it runs from _publish in it: Umbraco listed
		_publish/Views/… and the project's own files beside them"""
		(self.site / "_publish" / "Views").mkdir(parents=True)
		(self.site / "_publish" / "vns-harbor.json").write_text("{}")
		(self.site / "_publish" / "Views" / "Page.cshtml").write_text("a\n")
		site_history.snapshot(self.site, "auto")
		(self.site / "_publish" / "Views" / "Page.cshtml").write_text("b\n")
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Source</h1>\n")
		status, found = self.call("GET")
		self.assertEqual([item["path"] for item in found["files"]], ["Views/Page.cshtml"])
		status, versions = self.call("GET", "versions", "?path=Views/Page.cshtml")
		self.assertEqual((status, versions["versions"][0]["added"]), (200, 1))
		older = versions["versions"][1]["id"]
		status, done = self.call("POST", "rollback", body={"path": "Views/Page.cshtml", "since": older, "who": "Jane"})
		self.assertEqual((self.site / "_publish" / "Views" / "Page.cshtml").read_text(), "a\n")
		self.assertEqual((self.site / "Views" / "Home.cshtml").read_text(), "<h1>Source</h1>\n")

	def test_only_what_settings_edits_is_shown(self):
		"""App_Plugins, the site's program and appsettings were listed in Umbraco: only what its Settings edits is, and
		nothing else may be looked at or rolled back from there"""
		for path, text in (("appsettings.json", "{}"), ("wwwroot/js/x.js", "x"), ("Views/Partials/grid/a.cshtml", "a"),
						   ("wwwroot/css/site.css", "b"), ("wwwroot/scripts/main.js", "c"), ("Views/Shared/x.cshtml", "d")):
			(self.site / path).parent.mkdir(parents=True, exist_ok=True)
			(self.site / path).write_text(text + "\n")
		status, found = self.call("GET")
		self.assertEqual(sorted(item["path"] for item in found["files"]), ["Views/Partials/grid/a.cshtml", "wwwroot/css/site.css", "wwwroot/scripts/main.js"])
		self.assertEqual(self.call("GET", "versions", "?path=appsettings.json")[0], 403)
		self.assertEqual(self.call("POST", "accept", body={"path": "wwwroot/js/x.js"})[0], 403)

	def test_only_one_file_and_each_call_by_its_method(self):
		self.assertEqual(self.call("POST", "accept", body={"path": ""})[0], 400)
		self.assertEqual(self.call("GET", "accept", "?path=Views/Home.cshtml")[0], 405)
		self.assertEqual(self.call("POST", "clear", body={})[0], 404)
		self.assertEqual(self.call("POST", "rollback", body={"path": "../etc/passwd", "since": ""})[0], 403)
		self.assertEqual(self.call("POST", "rollback", body={"path": "Views/Partials/../../../etc/passwd", "since": ""})[0], 400)
		# Turned off in Harbor: nothing to see
		Path(site_history.SETTINGS).write_text(json.dumps({"off_sites": ["shop.example.com"]}))
		self.assertEqual(self.call("GET")[0], 409)

	def test_an_environment_on_another_server_is_asked_there(self):
		self.folders = {}
		self.prod = {"PROD_FOLDER": "www.shop.example.com"}
		asked = []

		def ask(system, site, target, method, path, raw=None):
			asked.append((site, target, method, path, json.loads(base64.b64decode(raw["data"])) if raw else None))
			body = {"files": [], "folder": "/var/www/www.shop.example.com", "snapshots": []}
			return {"status": 200, "type": "application/json", "data": base64.b64encode(json.dumps(body).encode()).decode()}

		self.remote[("shop.example.com", "prod")] = "kept"
		with mock.patch("harbor.environments.remote.ask", ask):
			status, found = self.call("GET", site=("shop.example.com", "prod"))
			self.assertEqual((status, found), (200, {"files": []}))
			self.call("POST", "rollback", body={"path": "Views/Home.cshtml", "since": "abc", "who": "Jane"}, site=("shop.example.com", "prod"))
		self.assertEqual(asked[0][:4], ("shop.example.com", "prod", "GET", "/api/sites/www.shop.example.com/changes?env=main"))
		self.assertEqual(asked[1][3], "/api/sites/www.shop.example.com/changes/rollback")
		self.assertEqual(asked[1][4], {"env": "main", "path": "Views/Home.cshtml", "since": "abc", "who": "Jane (Umbraco)"})
		# Its count on the card is read anew
		self.assertNotIn(("shop.example.com", "prod"), self.remote)


class PackageTests(unittest.TestCase):
	def test_only_users_with_settings_see_and_use_it(self):
		manifest = json.loads((PLUGIN / "umbraco-package.json").read_text())
		dashboard = next(item for item in manifest["extensions"] if item["alias"] == "VNS.Harbor.Changes")
		self.assertEqual(dashboard["conditions"], [{"alias": "Umb.Condition.SectionAlias", "match": "Umb.Section.Settings"}])
		controller = (ROOT / "nuget/HarborChangesController.cs").read_text()
		self.assertIn("AllowedSections.Contains(Umbraco.Cms.Core.Constants.Applications.Settings)", controller)
		self.assertEqual(controller.count("if (!Allowed"), 2)
		# Neither Clear nor turning Changes off from Umbraco
		self.assertEqual(re.findall(r'\[Http(?:Get|Post)\("([^"]*)"\)\]', controller), ["", "versions", "file", "accept", "rollback"])

	def test_texts_in_both_languages(self):
		keys = lambda name: set(re.findall(r"^\t\t(changes_\w+):", (PLUGIN / "lang" / name).read_text(), re.M))  # noqa: E731
		self.assertEqual(keys("en.js"), keys("da.js"))
		used = set(re.findall(r'#t\("(\w+)"', (PLUGIN / "changes.js").read_text()))
		self.assertFalse({f"changes_{key}" for key in used} - keys("en.js") - {"changes_state_"})

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_a_change_is_shown_line_by_line_with_unchanged_runs_folded(self):
		source = (PLUGIN / "changes.js").read_text()
		code = "\n".join(re.search(rf"^const {name} = .*$", source, re.M).group(0) for name in ("CONTEXT", "DIFF_LIMIT"))
		code += source[source.index("export function diffLines"):source.index("export default class")].replace("export ", "")
		before = "\n".join(f"line {n}" for n in range(1, 21)) + "\n"
		after = before.replace("line 10\n", "line ten\n") + "line 21\n"
		script = code + f"\nconsole.log(JSON.stringify(foldLines(diffLines({json.dumps(before)}, {json.dumps(after)}))));"
		shown = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(shown[0], ["fold", 6])
		self.assertIn(["-", "line 10", 10, None], shown)
		self.assertIn(["+", "line ten", None, 10], shown)
		self.assertEqual(shown[-1], ["+", "line 21", None, 21])
		self.assertEqual(shown[4:6], [["-", "line 10", 10, None], ["+", "line ten", None, 10]])
		self.assertIn(["fold", 4], shown)


class PublishMarkTests(unittest.TestCase):
	def test_an_environment_on_another_server_is_told_its_publish(self):
		"""The files a publish put in an environment on prod-01 (its program, App_Plugins) were listed as changed on the
		site: its Harbor is told when the upload starts and is done, so what it changes is the publish's"""
		from types import SimpleNamespace
		from harbor.environments.publish import Publish
		asked = []
		publish = Publish.__new__(Publish)
		publish.system, publish.target, publish.local = object(), "prod", False
		publish.site = SimpleNamespace(name="shop.example.com")
		publish.environment = SimpleNamespace(FOLDER="www.shop.example.com")
		with mock.patch("harbor.environments.remote.ask", lambda system, name, target, method, path, raw=None: asked.append(
				(name, target, method, path, json.loads(base64.b64decode(raw["data"]))))):
			publish.history_publishing(True)
			publish.history_publishing(False)
		self.assertEqual(asked, [("shop.example.com", "prod", "POST", "/api/sites/www.shop.example.com/changes/publishing", {"env": "main", "on": True}),
								 ("shop.example.com", "prod", "POST", "/api/sites/www.shop.example.com/changes/publishing", {"env": "main", "on": False})])
		# Harbor not there: the publish goes on
		with mock.patch("harbor.environments.remote.ask", side_effect=RuntimeError("no Harbor")):
			publish.history_publishing(True)
		source = (ROOT / "harbor/environments/publish.py").read_text()
		self.assertIn("self.history_publishing(True)\n                try:\n                    with during_publish(system, self.root) if self.local else nullcontext():\n                        self.rsync(\"-az\", \"--delete\"", source)
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn('@app.route("/api/sites/<name>/changes/publishing", methods=["POST"])', app)
		self.assertIn("threading.Thread(target=history_take_before, args=(session_obj.history_sites,), daemon=True).start()", app)


class NamedAsUmbracoTests(unittest.TestCase):
	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_files_are_named_as_settings_tree_has_them(self):
		"""Views/ErrorPage.cshtml said nothing of being a template: each file as Settings names it, by kind"""
		source = (PLUGIN / "changes.js").read_text()
		code = source[source.index("const KINDS = ["):source.index("// Lines of context")].replace("export ", "")
		paths = ["Views/ROOT.cshtml", "Views/Partials/singleblock/default.cshtml", "Views/Partials/MetaTags.cshtml",
				 "wwwroot/scripts/main.js", "wwwroot/css/site.css", "appsettings.json", "wwwroot/js/x.js"]
		script = code + f"\nconsole.log(JSON.stringify({json.dumps(paths)}.map((path) => {{ const w = whereOf(path); return [w.kind, w.name, w.folder, w.inside]; }})));"
		found = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(found, [["templates", "ROOT", "", "ROOT"],
								 ["partialViews", "default.cshtml", "singleblock", "singleblock/default.cshtml"],
								 ["partialViews", "MetaTags.cshtml", "", "MetaTags.cshtml"],
								 ["scripts", "main.js", "", "main.js"], ["stylesheets", "site.css", "", "site.css"],
								 ["other", "appsettings.json", "/", "/appsettings.json"], ["other", "x.js", "/wwwroot/js", "/wwwroot/js/x.js"]])
		# By Umbraco's own names, in the user's language
		self.assertIn('this.localize.term("treeHeaders_" + kind)', source)


if __name__ == "__main__":
	unittest.main()
