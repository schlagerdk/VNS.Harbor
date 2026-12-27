"""Settings, Changes: what each site's folders say of their history (1.0.283)"""
import ast
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))
import site_history  # noqa: E402

APP = ROOT / "admin/app.py"


class FakeApp:
	def route(self, *args, **kwargs):
		return lambda function: function


class HistorySitesTests(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		for name, value in (("HISTORY", os.path.join(self.tmp.name, "history")), ("SETTINGS", os.path.join(self.tmp.name, "history.json"))):
			if hasattr(site_history, name):
				self.addCleanup(setattr, site_history, name, getattr(site_history, name))
				setattr(site_history, name, value)
		self.site = Path(self.tmp.name, "www", "shop.example.com")
		self.site.mkdir(parents=True)
		(self.site / "app.py").write_text("print('hello')\n")
		tree = ast.parse(APP.read_text())
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_history_sites"]
		self.request = types.SimpleNamespace(method="GET", args={}, get_json=lambda silent=True: {})
		self.namespace = {"app": FakeApp(), "require_admin": lambda: None, "jsonify": lambda **data: data, "request": self.request,
			"site_history": site_history, "site_dirs": lambda: ["shop.example.com"], "ADMIN_SITE": "admin.example.com",
			"history_folders": lambda site: {"main": str(self.site)}, "history_ready": lambda site, folder: site_history.ensure(folder), "adopted_sites": lambda names: set(),
			"managed_by": lambda site: self.managed.get(site)}
		self.managed = {}
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "history_sites", "exec"), self.namespace)

	def folder(self):
		return self.namespace["api_history_sites"]()["sites"][0]["folders"][0]

	def test_chosen_files_history_cleared_alone(self):
		"""Clear history… lists the files the history holds, and clears chosen ones alone, on a path of its own: an older
		Harbor on an environment's server answers it not found, and never clears all instead"""
		tree = ast.parse(APP.read_text())
		wanted = ("history_folder_arg", "api_history_files", "api_history_clear_files")
		nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]

		class Refused(Exception):
			pass

		def abort(code, text=""):
			raise Refused(code)
		audited = []
		self.namespace.update(abort=abort, audit=audited.append, subprocess=__import__("subprocess"), site_arg=lambda data: data.get("site"))
		exec(compile(ast.Module(body=nodes, type_ignores=[]), "history_files", "exec"), self.namespace)
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('one')\n")
		site_history.snapshot(str(self.site), "auto")
		(self.site / "other.py").write_text("x = 1\n")
		self.request.args = {"site": "shop.example.com"}
		self.assertEqual(self.namespace["api_history_files"](), {"files": [{"path": "app.py", "versions": 1}, {"path": "other.py", "versions": 0}]})
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "env": "main", "paths": ["app.py"]}
		self.assertEqual(self.namespace["api_history_clear_files"](), {"ok": True, "gone": 1})
		self.assertEqual([item["path"] for item in site_history.kept_files(str(self.site))], ["other.py"])
		self.assertIn("Cleared the Changes history of 1 file of shop.example.com: app.py", audited)
		for sent in ({"site": "shop.example.com", "paths": []}, {"site": "shop.example.com", "paths": "app.py"},
		             {"site": "shop.example.com", "paths": ["../../etc/passwd"]}, {"site": "shop.example.com", "env": "staging", "paths": ["app.py"]}):
			self.request.get_json = lambda silent=True, sent=sent: sent
			with self.subTest(sent), self.assertRaises(Refused):
				self.namespace["api_history_clear_files"]()
		self.assertIn('@app.route("/api/history-sites/clear-files", methods=["POST"])', APP.read_text())

	def test_the_admin_site_has_no_changes(self):
		"""Its files are Harbor's own state, written all the time: its card showed Changes with them (1.0.294)"""
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("(!isTarget(env) || env.path) && !site.admin && !site.changes_off", source)
		node = next(item for item in ast.parse(APP.read_text()).body if isinstance(item, ast.FunctionDef) and item.name == "history_folder")

		class Refused(Exception):
			pass

		def abort(code, text=""):
			raise Refused(code)
		namespace = {"site_arg": lambda data: data["site"], "ADMIN_SITE": "admin.example.com", "abort": abort,
			"history_folders": lambda site: {"main": "/var/www/" + site}, "require_site": lambda site, key, action: None}
		exec(compile(ast.Module(body=[node], type_ignores=[]), "history_folder", "exec"), namespace)
		with self.assertRaises(Refused):
			namespace["history_folder"]("admin.example.com", "")
		self.assertEqual(namespace["history_folder"]("shop.example.com", ""), ("shop.example.com", "main", "/var/www/shop.example.com"))

	def test_a_changed_file_opens_its_diff_and_rolls_back_there(self):
		"""A changed file's row opens its diff, and has no button of its own: Roll back… is in the diff, beside the version
		it brings back, not on the row where it only opened the diff anyway (1.0.294)"""
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index("function changesDraw(view)")
		draw = source[start:source.index("function changesClearButton(view)", start)]
		self.assertIn('className: "changes-file", title: `The versions of /${where.shown}`, onclick: () => run(() => changesCompare(view, file))', draw)
		rows = draw[draw.index("const rows = view.files.map("):draw.index("$(\"#changes-body\")")]
		self.assertNotIn("tonedButton(", rows)
		start = source.index("async function changesCompare(view, file)")
		# Its path as the list says it, from the site's folder: /Views/Website.cshtml in both
		self.assertIn("el(\"small\", { textContent: `/${where.shown}`", draw)
		self.assertIn("el(\"code\", { textContent: `/${changesWhere(view, file.path).shown}`", source[start:start + 3000])
		self.assertIn('tonedButton("Roll back…", "undo", "purple", () => run(() => changesRollback(view, file, chosen)))', source[start:start + 3000])

	def test_accept_in_a_files_diff_accepts_that_file_alone(self):
		"""Accept in a file's diff accepts that file, never the others not seen yet; the list's says how many it takes
		(1.0.294)"""
		source = (ROOT / "admin/static/app.js").read_text()
		start = source.index("async function changesCompare(view, file)")
		compare = source[start:source.index("async function changesRollback(", start)]
		self.assertIn('tonedButton("Accept file", "check", "green", () => run(() => changesAccept(view, file)))', compare)
		self.assertIn("const listedNow = !view.since && view.files.some((item) => item.path === file.path);", compare)
		# Close goes back to the list (Esc too), and there is no Back beside Roll back…
		self.assertIn('textContent: "Close", title: "Back to the list of changed files", onclick: () => view.back()', compare)
		self.assertNotIn('tonedButton("Back"', compare)
		self.assertIn("json: { env: view.key, path: file.path }", source)
		self.assertIn('tonedButton("Accept all changes", "check", "green", () => run(() => changesAccept(view)))', source)
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn("site_history.accept(folder, path, changes_who(data) if path else \"\")", app)

	def test_changes_can_be_cleared_and_turned_off_where_they_are_seen(self):
		"""An administrator clears a folder's history and turns its Changes off from Changes itself, as Settings does it,
		through the same calls: never offered to a user (1.0.294)"""
		source = (ROOT / "admin/static/app.js").read_text()
		# In its header, small, beside its title: not at its foot beside Accept all changes
		self.assertIn("const admin = currentUser.admin && !view.since ? [...(!view.settings && !count && history.length ? [changesExcludeButton(view, history)] : []), ...(clearable ? [changesClearButton(view)] : []),\n\t\t...(view.settings ? [] : [changesOffButton(view)])] : [];", source)
		self.assertIn('$("#changes-head-actions").replaceChildren(...admin);', source)
		self.assertIn('<div id="changes-head-actions" class="changes-head-actions"></div>', (ROOT / "admin/templates/index.html").read_text())
		# Not left after it was cleared: its start alone with nothing changed has nothing to clear
		self.assertIn("const clearable = !view.settings && (view.snapshots.length > 1 || count > 0);", source)

	def test_changes_opened_from_settings_leave_out_clear_and_turn_off(self):
		"""Settings, Changes' row has Clear history… and On/Off beside its Changes button: the dialog it opens does not
		repeat them (1.0.313)"""
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('changesView = { site, env, key: changesKey(env), since: "", settings, server:', source)
		self.assertIn('() => openChanges(listed, env, "", true));', source)
		self.assertIn("() => openChanges(there, its, envVia(listed, env), true));", source)
		# A card's Changes still has them
		self.assertIn('addWork("Changes", () => openChanges(site, env), "group-start changes-button");', source)
		start = source.index("function changesClearButton(view)")
		body = source[start:source.index("function changesRecount(view)", start)]
		# ?site= too: an environment's server is asked them only with it (env_via_allows)
		self.assertIn('askClearHistory(button, name, historyCall("", view.site.name, view.key, view.server),', body)
		call = source[source.index("const historyCall = "):source.index("async function askClearHistory(")]
		self.assertIn('api(viaPath(via, `/api/history-sites/${action}?site=${encodeURIComponent(site)}`), { method: "POST", json: { site, ...(env ? { env } : {}), ...body }', call)
		self.assertIn('api(`/api/history-sites?site=${encodeURIComponent(view.site.name)}`, { method: "PUT", json: { site: view.site.name, env: view.key, on: false }, server: view.server })', body)
		self.assertIn('tonedButton("Clear history…", "trash", "red"', body)
		self.assertIn('tonedButton("Turn off", "x", "red"', body)

	def test_an_environment_of_a_site_elsewhere_says_whose_it_is(self):
		"""Harbor Master left it out only once the overview had read every member: linux-02's environment came and went"""
		self.assertEqual(self.namespace["api_history_sites"]()["sites"][0]["managed"], "")
		self.managed["shop.example.com"] = {"site": "shop", "host": "Linux-01.example.com"}
		self.assertEqual(self.namespace["api_history_sites"]()["sites"][0]["managed"], "linux-01")

	def test_files_changed_while_it_is_off_are_no_history(self):
		"""Turned off, 111 said 39 KB and Clear history… with its start alone: its files had changed since"""
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('changed')\n")
		self.assertEqual(self.folder()["changed"], 1)
		site_history.track("shop.example.com", False)
		self.assertEqual(self.folder()["changed"], 0)
		self.assertEqual(self.folder()["snapshots"], 1)

	def test_turned_off_with_its_start_alone_takes_no_room(self):
		"""Turned off with nothing changed since its start: its start goes, and it is started again when turned on"""
		site_history.ensure(str(self.site))
		self.request.method = "PUT"
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "on": False}
		self.namespace.update(site_arg=lambda data: data["site"], abort=lambda *args: None, audit=lambda text: None)
		self.namespace["api_history_sites"]()
		self.assertFalse(site_history.started(str(self.site)))

	def test_turned_off_with_a_history_keeps_it(self):
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('changed')\n")
		site_history.snapshot(str(self.site), "auto")
		self.request.method = "PUT"
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "on": False}
		self.namespace.update(site_arg=lambda data: data["site"], abort=lambda *args: None, audit=lambda text: None)
		self.namespace["api_history_sites"]()
		self.assertEqual(site_history.count(str(self.site)), 2)


	def test_one_folder_turned_on_while_the_site_is_off_turns_on_alone(self):
		"""The site off, one environment On: the site with it, the others staying off"""
		self.namespace["history_folders"] = lambda site: {"main": str(self.site), "staging": str(self.site)}
		self.namespace.update(site_arg=lambda data: data["site"], abort=lambda *args: None, audit=lambda text: None, threading=types.SimpleNamespace(
			Thread=lambda **kwargs: types.SimpleNamespace(start=lambda: None)), history_snapshot=lambda *args: None)
		site_history.track("shop.example.com", False)
		self.request.method = "PUT"
		self.request.get_json = lambda silent=True: {"site": "shop.example.com", "env": "staging", "on": True}
		self.namespace["api_history_sites"]()
		self.assertTrue(site_history.tracked("shop.example.com", "staging"))
		self.assertFalse(site_history.tracked("shop.example.com", "main"))

	def test_a_history_left_from_an_older_harbor_is_counted_as_its_changes_says(self):
		"""After an update that left out more, the list said 3 changed and Changes said nothing: both say what it is now"""
		site_history.ensure(str(self.site))
		(self.site / "app.py").write_text("print('changed')\n")
		exclude = Path(site_history.git_dir(str(self.site)), "info", "exclude")
		exclude.write_text("# an older Harbor's list\n")
		self.assertEqual(self.folder()["changed"], 1)
		self.assertEqual([item["path"] for item in site_history.changes(str(self.site))], ["app.py"])
		self.assertEqual(self.folder()["snapshots"], 1)

	def test_an_environment_in_a_folder_of_its_own_is_listed_under_its_site_alone(self):
		"""kikayo's environments (help.kikayo.dk in its own folder) were listed again as sites of their own"""
		self.namespace["site_dirs"] = lambda: ["shop.example.com", "help.example.com"]
		self.namespace["adopted_sites"] = lambda names: {"help.example.com"}
		listed = [item["site"] for item in self.namespace["api_history_sites"]()["sites"]]
		self.assertEqual(listed, ["shop.example.com"])
		# Asked for by name (its main site's server asks for it so): still there
		self.request.args = {"site": "help.example.com"}
		self.assertEqual([item["site"] for item in self.namespace["api_history_sites"]()["sites"]], ["help.example.com"])


class ManagedOnListedTests(unittest.TestCase):
	def test_a_member_s_environment_is_left_out_before_the_overview_has_read_it(self):
		"""Convert DB, Export Site and Changes on Harbor Master: linux-02's one site, an environment of a site on linux-01,
		was shown or not as the overview had read the members yet (managedElsewhere): its own answer says it now"""
		import json
		import subprocess
		text = (ROOT / "admin/static/app.js").read_text()
		start = text.index("\nfunction managedOnListed(") + 1
		source = text[start:text.index("\n}\n", start) + 2]
		harness = """
let master = true;
const masterSettings = () => master;
const $ = () => ({ content: "harbor.example.com" });
const joinedMembers = () => ["linux-01", "Linux-02"];
%s
const out = [managedOnListed("linux-01"), managedOnListed("linux-02"), managedOnListed("harbor"), managedOnListed("elsewhere"), managedOnListed("")];
master = false;
out.push(managedOnListed("linux-01"));
console.log(JSON.stringify(out));
""" % source
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [True, True, True, False, False, False])
		for panel in ("async function openConvertSettings(", "async function openExportSettings(", "async function openChangesSettings("):
			body = text[text.index(panel):]
			self.assertIn("managedOnListed(item.managed)", body[:body.index("\n}\n")], panel)



class ChangesChipsTests(unittest.TestCase):
	def test_chips_count_and_filter_the_sites(self):
		"""Changes has the overview's chips: how many sites have changes, a history, are on or off; one chosen filters"""
		text = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('Object.assign(node.dataset, { changed: changed ? "1" : "", kept: kept ? "1" : "", on: siteOn ? "1" : "", off: off ? "1" : "" });', text)
		chips = text[text.index("function sitesChips("):]
		chips = chips[:chips.index("\n}\n")]
		self.assertIn("(chip.pair ? paired(chip) : chip.always ? chip.n > 0 : chip.n > 0 && chip.n < groups.length)", chips)
		self.assertIn('key === "all" ? null : chips.find((chip) => chip.key === key).test', chips)
		self.assertIn('sitesChips($("#server-changes-list"), $("#changes-filter"), $("#changes-chips")', text)
		# Convert DB: a chip a database engine, where the sites run on more than one
		self.assertIn('node.dataset.engines = [...new Set(items.map((item) => item.unreached ? "" : item.engine).filter(Boolean))].join(" ");', text)
		self.assertIn('sitesChips($("#server-convert-list"), $("#convert-filter"), $("#convert-chips")', text)
		self.assertIn('id="convert-chips" class="stats changes-chips" hidden', (ROOT / "admin/templates/index.html").read_text())
		sites = text[text.index("function applySitesFilter("):]
		sites = sites[:sites.index("\n}\n")]
		self.assertIn("&& (!chosen || chosen(group))", sites)
		# A chip chosen opens the servers it finds sites on, as typed words do (they stayed folded, what it found unseen);
		# their chevron hidden then, so it is never there doing nothing
		self.assertIn('holdPaneOpen(pane, filtering || pane.classList.contains("only-empty"));', sites)
		# Usage too (1.6.61): its chevron turned under a search, and nothing folded
		usage = text[text.index("function applyUsageFilter("):]
		self.assertIn('holdPaneOpen(pane, words.length > 0 || pane.classList.contains("only-empty"));', usage[:usage.index("\n}\n")])
		held = text[text.index("function holdPaneOpen("):]
		held = held[:held.index("\n}\n")]
		self.assertIn('pane.classList.toggle("fold-open", open);', held)
		self.assertIn("if (fold) fold.hidden = open;", held)
		fold = text[text.index("function serverFold("):]
		self.assertIn('if (section.classList.contains("fold-open")) return;', fold[:fold.index("\n}\n")])
		self.assertIn('id="changes-chips" class="stats changes-chips" hidden', (ROOT / "admin/templates/index.html").read_text())

	def test_on_and_off_are_there_when_one_environment_differs(self):
		"""Ten sites on, one of them with an environment off: neither On nor Off was there"""
		import json
		import subprocess
		text = (ROOT / "admin/static/app.js").read_text()
		def lift(start, end):
			at = text.index(start)
			return text[at:text.index(end, at) + len(end)]
		harness = """
const searchWords = () => [], matchesWords = () => true, applySitesFilter = (list, words, none, test) => { found = test ? groups.filter(test).length : groups.length; };
let groups = [], found = 0;
const el = (tag, props, ...children) => ({ ...props, children });
%s
%s
const chips = (...sites) => {
	groups = sites.map((dataset) => ({ dataset }));
	const box = { replaceChildren(...nodes) { this.nodes = nodes; } };
	sitesChips({ querySelectorAll: () => groups }, { value: "" }, box, "", CHANGES_CHIPS, "off", () => null);
	return [box.nodes.map((node) => node.children.map((child) => child.textContent).join(" ")), found];
};
const on = { on: "1", off: "" }, off = { on: "", off: "1" }, mixed = { on: "1", off: "1" };
console.log(JSON.stringify([chips(on, on, mixed), chips(on, off), chips(on, on), chips(off, off)]));
""" % (lift("const CHANGES_CHIPS = ", "\n];"), lift("function sitesChips(", "\n}\n"))
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		self.assertEqual(json.loads(result.stdout), [[["3 All", "3 On", "1 Off"], 1], [["2 All", "1 On", "1 Off"], 1], [["2 All"], 2], [["2 All"], 2]])

	def test_umbraco_access_leads_to_the_site_it_is_about(self):
		import json
		import subprocess
		text = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("showInChangesSettings(site, target)", text.split("async function umbracoAccessDialog(")[1].split("\n}")[0])
		self.assertIn('if (changesFocus && tab === "changes") focusChangesSite();', text)
		code = "let changesFocus" + text.split("let changesFocus")[1].split("function applyChangesFilter()")[0]
		harness = """
const rung = [], filter = { value: "other" }; let changesChip = "kept", went = "", unfolded = 0;
const pane = (server, folded) => ({ dataset: { harborServer: server }, folded, querySelector: () => ({ click: () => unfolded++ }) });
const group = (site, on, server, folded) => ({ dataset: { site, on }, name: site + "@" + server, pane: pane(server, folded),
	closest(what) { return what.endsWith(".folded") && !folded ? null : this.pane; }, querySelectorAll: () => ["main", "staging"].map((env) => ({ dataset: { env }, name: site + "@" + server + "/" + env })) });
const groups = [group("a.example.com", "1", "web-1"), group("a.example.com", "1", "web-2", true), group("b.example.com", "", "web-1")];
const $ = (what) => what === "#changes-filter" ? filter : { querySelectorAll: () => groups };
const userServerOf = () => "", go = (hash) => { went = hash; }, applyChangesFilter = () => {}, ringTargets = ([item]) => rung.push(item.name);
""" + code + """
for (const [name, env, server] of [["a.example.com", "staging", "web-2"], ["b.example.com", "staging", "web-1"], ["gone.example.com", "main", ""]]) {
	showInChangesSettings({ name, harbor_server: server }, env);
	focusChangesSite();
}
console.log(JSON.stringify([rung, filter.value, changesChip, went, unfolded, changesFocus]));
"""
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		# An environment's own line on its own server, or the whole site where that is off; one not listed rings nothing
		self.assertEqual(json.loads(result.stdout), [["a.example.com@web-2/staging", "b.example.com@web-1"], "", "all", "#server/changes", 1, None])

	def test_a_history_cleared_on_another_server_leaves_no_changes_button(self):
		"""Clear history… on an environment on another server left its Changes button with the count it had: the button
		follows what that server answers now, and its status is read anew after Clear or On | Off there"""
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('end.querySelector(".changes-button")?.remove();', source)
		self.assertIn("changesOpen({ env: { ...env, changes: changedThere, kept: keptThere }, folder: null }, on, true)", source)
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn("ENV_VIA_CHANGES.fullmatch(path) or ENV_VIA_HISTORY_CLEAR.fullmatch(path) or ENV_VIA_HISTORY_CLEAR_FILES.fullmatch(path)\n", app)

	def test_drawn_again_where_it_was_looked_at(self):
		"""Clear history… far down Settings, Changes sent the page back to the top: it is drawn again as tall as it was,
		and scrolled back to where it was"""
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('const redraw = () => serverTabOpen("changes") ? keepingScroll($("#server-changes-list"), () => openChangesSettings()) : null;', source)
		helper = source[source.index("async function keepingScroll("):source.index("async function openChangesSettings(")]
		self.assertIn("list.style.minHeight = `${list.offsetHeight}px`;", helper)
		self.assertIn("scroller.scrollTop = top;", helper)

	def test_clear_history_files_can_all_be_chosen_at_once(self):
		"""Clear history…'s files had no Select all: the confirmation has it over its options, as Sync's list has"""
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('options, optionsLabel: "Files",', source)
		code = source[source.index("function ask({"):source.index("// ------------------------------------------------------------------ views")]
		self.assertIn('head.hidden = !optionsLabel || choices.length < 2;', code)
		self.assertIn('for (const box of choices) box.checked = !all;', code)
		# No button while nothing is chosen; all of them clears the whole history
		self.assertIn("okButton.hidden = !ok;", code)
		self.assertIn('return !count ? "" : count === chosen.length ? "Clear history" : `Clear ${count} file${count === 1 ? "" : "s"}`;', source)
		self.assertIn("const paths = chosen.length === files.length ? [] : chosen;", source)
		# One file alone: chosen at once, its button there
		self.assertIn('icon: "file", tone: "red", checked: files.length === 1, hint: file.path };', source)
		# Close rows that scroll up and down alone (a sideways bar and wide gaps before)
		css = (ROOT / "admin/static/style.css").read_text()
		self.assertIn(".prompt-options.many { max-height: min(300px, 40vh); overflow-x: hidden;", css)
		self.assertIn("#dlg-prompt .prompt-options.compact label.sync-option { min-width: 0; margin: 0;", css)
		self.assertIn('id="prompt-select-all" class="cancel-link sync-select-all">Select all</button>', (ROOT / "admin/templates/index.html").read_text())

	def test_a_sites_excludes_are_set_where_its_changes_are_seen(self):
		"""Exclude…: a site's list in Settings, Changes (also sent to an environment's server), and one file from its
		versions in Changes; in History's header too, never at the foot of Changes, beside Accept all changes"""
		source = (ROOT / "admin/static/app.js").read_text()
		foot = source[source.index('$("#changes-actions").replaceChildren('):]
		self.assertNotIn("changesExcludeButton", foot[:foot.index(");\n")])
		self.assertIn('tonedButton("Exclude…", "eye-off", "gray"', source[source.index("function excludeButton("):])
		calls = source[source.index("const excludeCalls = "):source.index("function changesExcludeFile(")]
		self.assertIn('{ method: "PUT", json: { site, excludes: lines }', calls)
		# And in Settings, Changes, on each site that is on: here, and the same list sent to its environments on other servers
		self.assertIn("...(siteOn ? [settingsExclude(item)] : []), clearAll, changesState(total, onOff(", source)
		self.assertIn("await onRemotes(item, ({ env, via }) => excludeCalls(via, env.folder).save(kept));", source)
		# Harbor's own list shown beside it (uSync/, umbraco/Data/, *.pdf …), folded, only to look at; commas split too
		self.assertIn("return jsonify(excludes=site_history.site_excludes(site), system=site_history.system_excludes(os.path.join(WEB_ROOT, site)))", (ROOT / "admin/app.py").read_text())
		self.assertIn('el("summary", {}, svgIcon("lock"), el("span", { textContent: `Always left out by Harbor · ${count}` })),', source)
		self.assertIn("const lines = () => area.value.split(/[\\n,]/)", source)
		# One list for every site, in the Changes history card, sent to every server
		card = source[source.index("function historyCard("):source.index("function signInCard(")]
		self.assertIn('api(viaPath(server, "/api/history-settings"), { method: "PUT", json: { excludes: lines } })', card)
		self.assertIn("actions: [exclude, ...(months !== 0 && history.histories ? [cleanup] : [])] });", card)
		# Harbor's own shown there alone, not in a site's
		self.assertIn("done: redraw, showSystem: true });", card)
		self.assertIn("const count = showSystem ? system.reduce(", source)
		self.assertIn("threading.Thread(target=history_follow_excludes, daemon=True).start()", (ROOT / "admin/app.py").read_text())
		self.assertIn("textarea.exclude-lines { width: 100%; height: 120px; resize: none;", (ROOT / "admin/static/style.css").read_text())
		app = (ROOT / "admin/app.py").read_text()
		route = app[app.index("def api_history_excludes():"):app.index('@app.route("/api/history-sites/files"')]
		self.assertIn("kept = site_history.set_site_excludes(site, lines)", route)
		self.assertIn("history_ready(site, folder)", route)
		self.assertIn("return site_history.ensure(folder, history_skip(site, folder), site_history.site_excludes(site))", app)
		self.assertIn("site_history.nightly(folders, {folder: site_history.site_excludes(site) for site, folder in tracked})", app)

	def test_the_filter_follows_what_another_server_answers(self):
		"""With history showed a site whose history on another server was just cleared: drawn first as that server said
		last, it kept With history after it answered none. And one server's part drawn again was shown unfiltered until
		every server had answered"""
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("const keptNow = item.folders.some(hasHistory) || remoteKept.has(item.site);", source)
		self.assertIn('group.dataset.kept = keptNow ? "1" : "";', source)
		self.assertIn("		if (section) applyChangesFilter();\n		if (server || section) return;", source)

	def test_clear_history_shows_a_spinner_while_it_clears(self):
		"""Clear history… said nothing while it worked: once asked, its button has a spinner (busyClick) until it is done,
		in Settings, Changes and in a site's Changes"""
		source = (ROOT / "admin/static/app.js").read_text()
		code = source[source.index("async function askClearHistory("):source.index("const clearedText = ")]
		self.assertLess(code.index("await ask("), code.rindex("await busyClick(button, async () => {"))
		self.assertLess(code.rindex("await busyClick(button"), code.index('call("clear")'))
		for start in ("const clearButton = (name, call) => {", "function changesClearButton(view) {"):
			self.assertIn("askClearHistory(button, name, ", source[source.index(start):][:600])

	def clear_all(self, answer, failing=()):
		"""Clear all history… clicked: the calls made and what was said"""
		import json
		import subprocess
		text = (ROOT / "admin/static/app.js").read_text()
		start = text.index("		const clearAllButton = ")
		button = text[start:text.index("\n		};\n", start) + 5]
		start = text.index("const historyCall = ")
		call = text[start:text.index("\n// Clear history…", start)]
		harness = """
const calls = [], said = [], failing = %s;
const viaPath = (via, path) => (via ? `/via/${via}` : "") + path;
const api = async (path, options) => { calls.push([path, options.json]); if (failing.some((name) => path.includes(name))) throw new Error("no answer"); return {}; };
const ask = async (question) => { said.push(question.message); return %s; };
const toast = (message, tone) => said.push(tone + ": " + message);
const busyClick = (button, work) => work();
const run = (work) => work();
const loadSites = () => null, redraw = () => null, server = "";
const tonedButton = (text, icon, tone, onclick) => ({ onclick, classList: { add() {} } });
const remotesOf = () => [{ env: { folder: "www.example.com", binding: "www.example.com" }, via: "shop@prod" }, { env: { folder: "qa.example.com", binding: "qa.example.com" }, via: "shop@qa" }];
%s
%s
(async () => {
	await clearAllButton({ site: "shop.example.com" }, () => ["shop.example.com", "www.example.com"]).onclick();
	console.log(JSON.stringify({ calls, said }));
})();
""" % (json.dumps(list(failing)), json.dumps(answer), call, button)
		result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr)
		return json.loads(result.stdout)

	def test_all_history_of_a_site_is_cleared_at_once(self):
		"""Clear all history…: the main site and its environments here in one call (no env), and each on another server"""
		done = self.clear_all(True)
		self.assertEqual([path for path, _ in done["calls"]], ["/api/history-sites/clear?site=shop.example.com",
			"/via/shop@prod/api/history-sites/clear?site=www.example.com", "/via/shop@qa/api/history-sites/clear?site=qa.example.com"])
		self.assertEqual([sent for _, sent in done["calls"]], [{"site": "shop.example.com"}, {"site": "www.example.com"}, {"site": "qa.example.com"}])
		self.assertIn("shop.example.com, www.example.com", done["said"][0])
		self.assertEqual(done["said"][1], "ok: All history of shop.example.com is cleared.")

	def test_all_history_is_not_cleared_unasked_and_one_that_fails_is_named(self):
		self.assertEqual(self.clear_all(False)["calls"], [])
		done = self.clear_all(True, ["qa.example.com"])
		self.assertEqual(len(done["said"]), 2)
		self.assertTrue(done["said"][1].startswith("error: Not cleared"))
		self.assertIn("qa.example.com", done["said"][1])
		self.assertNotIn("www.example.com", done["said"][1])

if __name__ == "__main__":
	unittest.main()
