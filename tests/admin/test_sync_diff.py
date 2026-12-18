"""Sync settings' What differs, and a status that is true: settings said to wait for a sync while the destination had
the same files (reached by a publish, or an Umbraco upgrade on both) are up to date"""
import ast
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def lifted(names, **namespace):
	tree = ast.parse((ROOT / "admin/app.py").read_text())
	nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
	for node in nodes:
		node.decorator_list = []
	exec(compile(ast.Module(body=nodes, type_ignores=[]), "app.py", "exec"), namespace)
	return namespace


class ConfirmTests(unittest.TestCase):
	def setUp(self):
		self.answers = {}
		self.asked = []
		self.there = {"settings": "one"}
		self.ns = lifted({"sync_differs", "sync_same_forget", "confirm_history"}, time=time, threading=threading, SYNC_SAME={},
			SYNC_SAME_LOCK=threading.Lock(), current_prints=lambda site, environment: self.there)

	def differs(self, system, site, source, destination, kind):
		self.asked.append((source, destination))
		count = self.answers.get(destination)
		return count, "" if count is None else f"print {count}"

	def confirm(self, destination, changed, prints=None):
		history = {"settings": {"last": {"ok": True}, "changed": changed}}
		with mock.patch("harbor.environments.compare.differs", self.differs), mock.patch("harbor.sites.actions.site_named", lambda system, name: name), \
				mock.patch("harbor.core.system.System", lambda: None):
			return self.ns["confirm_history"]("shop.example.com", "main", destination, history, prints or {"settings": "abc"})["settings"]["changed"]

	def counted(self, destination):
		history = {"settings": {"last": {"ok": True}, "changed": True}}
		with mock.patch("harbor.environments.compare.differs", self.differs), mock.patch("harbor.sites.actions.site_named", lambda system, name: name), \
				mock.patch("harbor.core.system.System", lambda: None):
			return self.ns["confirm_history"]("shop.example.com", "main", destination, history, {"settings": "abc"})["settings"]["differs"]

	def test_each_kind_says_how_many_files_differ(self):
		self.answers = {"stage": 4}
		history = {"settings": {"changed": True}, "content": {"changed": False}}
		with mock.patch("harbor.environments.compare.differs", self.differs), mock.patch("harbor.sites.actions.site_named", lambda system, name: name), \
				mock.patch("harbor.core.system.System", lambda: None):
			found = self.ns["confirm_history"]("shop.example.com", "main", "stage", history, {"settings": "abc"})
		self.assertEqual(found, {"settings": {"changed": True, "differs": 4, "differs_print": "print 4"}, "content": {"changed": False}})

	def test_the_same_files_are_up_to_date(self):
		self.answers = {"prod": 0, "stage": 4}
		self.assertIs(self.confirm("prod", True), False)
		self.assertIs(self.confirm("stage", True), True)
		# Not known (Windows, another server's source): as the fingerprint says
		self.assertIs(self.confirm("windows", True), True)

	def test_both_cards_say_the_same_of_a_sync(self):
		# Test said Up to date and Production Changes not synced: only the sending site's card compared the files
		self.ns = lifted({"sync_differs", "confirm_history", "add_sync_history"}, time=time, threading=threading, SYNC_SAME={},
			SYNC_SAME_LOCK=threading.Lock(), current_prints=lambda site, environment: self.there, WEB_ROOT="/var/www", os=__import__("os"),
			_data_sync_module=mock.Mock(), name_history=lambda history: history, settings_behind=lambda *args: "")
		for count, changed in ((0, False), (3, True)):
			with self.subTest(count=count):
				self.ns["SYNC_SAME"].clear()
				self.answers = {"prod": count}
				destinations, sources = [{"id": "prod", "settings": True, "data": []}], [{"id": "main", "settings": True, "data": []}]
				with mock.patch("harbor.environments.compare.differs", self.differs), mock.patch("harbor.sites.actions.site_named", lambda system, name: name), \
						mock.patch("harbor.core.system.System", lambda: None), \
						mock.patch("harbor.environments.history.between", lambda *args: {"settings": {"last": {"ok": True}, "changed": True}}):
					self.ns["add_sync_history"]("shop.example.com", "main", destinations, [])
					self.ns["add_sync_history"]("shop.example.com", "prod", [], sources)
				self.assertIs(destinations[0]["history"]["settings"]["changed"], changed)
				self.assertEqual(sources[0]["history"], destinations[0]["history"])

	def test_compared_only_when_not_up_to_date_and_kept_a_while(self):
		self.answers = {"prod": 0}
		self.assertIs(self.confirm("prod", False), False)
		self.assertEqual(self.asked, [])
		# Never synced: compared too, for the count on its What differs
		self.assertIsNone(self.confirm("prod", None))
		self.assertEqual(self.asked, [("main", "prod")])
		# Kept for what the source has now
		self.confirm("prod", True)
		self.confirm("prod", True)
		self.assertEqual(len(self.asked), 1)
		# The source changed again: compared anew
		self.confirm("prod", True, {"settings": "def"})
		self.assertEqual(len(self.asked), 2)

	def test_counted_anew_when_the_destination_changed(self):
		# The card said 9 while What differs listed 8: a file changed on the destination after it was counted
		self.answers = {"prod": 9}
		self.confirm("prod", True)
		self.answers = {"prod": 8}
		self.there = {"settings": "two"}
		self.assertEqual(self.counted("prod"), 8)

	def test_what_differs_forgets_the_count_kept(self):
		self.answers = {"prod": 9}
		self.confirm("prod", True)
		self.answers = {"prod": 8}
		self.ns["sync_same_forget"]("shop.example.com", "main", "prod")
		self.assertEqual(self.counted("prod"), 8)
		self.assertEqual(len(self.asked), 2)


class WaitingTests(unittest.TestCase):
	"""The filter above the sites: which have settings or data changed since they were last synced"""
	def waits(self, entries, changed, differs=3, may=lambda source, action: True, kinds=("content",)):
		self.asked = []

		def allowed(config, source, destination):
			if destination == "main":
				raise ValueError("The main site does not receive settings")

		def counted(site, source, destination, kind, prints):
			self.asked.append((source, destination, kind))
			return differs, "print"
		ns = lifted({"sync_waits", "confirm_history"}, os=__import__("os"), WEB_ROOT="/var/www", target_ids=lambda root: ["prod", "stage"],
			current_prints=lambda site, source: {"settings": "now"}, sync_differs=counted,
			_data_sync_module=mock.Mock(settings_allowed=allowed, kinds=lambda config, source, destination: list(kinds)))
		with mock.patch("harbor.core.system.System", lambda: None), mock.patch("harbor.environments.history.entries", lambda system, site: entries), \
				mock.patch("harbor.environments.history.between", lambda system, site, source, destination, kinds, now:
					{kind: {"last": {"ok": True}, "changed": changed.get(kind)} for kind in kinds}):
			return ns["sync_waits"]("shop.example.com", may)

	def test_settings_and_data_that_changed_wait(self):
		entries = [{"from": "main", "to": "prod", "ok": True}]
		self.assertEqual(self.waits(entries, {"settings": True, "content": True}), ["settings", "data"])
		self.assertEqual(self.waits(entries, {"settings": False, "content": True}), ["data"])
		self.assertEqual(self.asked, [("main", "prod", "content")], "what has not changed is not compared")

	def test_nothing_waits_where_the_files_are_the_same_or_it_was_never_synced(self):
		self.assertEqual(self.waits([{"from": "main", "to": "prod", "ok": True}], {"settings": True}, differs=0), [])
		for entries in ([], [{"from": "main", "to": "prod", "ok": False}], [{"from": "main", "to": "gone", "ok": True}]):
			self.assertEqual(self.waits(entries, {"settings": True}), [])
			self.assertEqual(self.asked, [])

	def test_one_known_to_wait_is_not_compared_again(self):
		entries = [{"from": "main", "to": "prod", "ok": True}, {"from": "main", "to": "stage", "ok": True}]
		self.assertEqual(self.waits(entries, {"settings": True}), ["settings"])
		self.assertEqual(len(self.asked), 1)

	def test_a_user_is_told_only_of_what_they_may_sync(self):
		entries = [{"from": "main", "to": "prod", "ok": True}]
		self.assertEqual(self.waits(entries, {"settings": True, "content": True}, may=lambda source, action: action == "sync_data"), ["data"])


class DialogTests(unittest.TestCase):
	def test_each_destination_says_it_is_checked_until_its_status_is_there(self):
		source = (ROOT / "admin/static/app.js").read_text()
		opened = source[source.index("function openSyncDialog("):source.index("const syncAsked = ")]
		before, after = opened.split("syncDialog.showModal();")
		self.assertIn('className: "sync-status loading"', before)
		self.assertIn("Checking what differs…", before)
		# The spinner goes with the answer (applySyncStatus takes the card's .sync-status away), and when there is none
		self.assertIn("applySyncStatus(true);", after)
		self.assertIn('".sync-status.loading .diff"', after)
		self.assertIn('card.querySelector(".sync-status")?.remove();', source)
		# Another site's answer is not shown: the site is part of what was asked
		self.assertIn("syncAsked() !== asked", after)
		self.assertIn("const syncAsked = () => [syncForm.dataset.site,", source)

	def test_what_differs_is_offered_on_a_settings_destination_that_is_not_up_to_date(self):
		source = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('if (!current) {', source)
		self.assertIn('tonedButton("What differs", "eye", "blue", () => openSyncDiff(', source)
		self.assertIn('kind: data ? "data" : "settings"', source)
		self.assertIn("/sync-diff?${query()}", source)
		self.assertIn("/sync-diff/file?${view.query({ path: file.path })}", source)
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn('@app.route("/api/sites/<site>/sync-diff")', app)
		self.assertIn('if not access.can(me(), site, source, "sync_data" if kind == "data" else "sync_settings"):', app[app.index("def sync_diff_args"):])
		# The dashboard in Umbraco and the Sync dialog both get the status that is true
		self.assertIn('item["history"] = name_history(confirm_history(site, here, item["id"],', app)
		self.assertIn('found[destination] = {"history": name_history(confirm_history(site, source, destination,', app)
		self.assertIn('found[destination] = {"history": name_history(confirm_history(site, source, destination, history.between(system, site, source, destination, kinds, mine), mine)),', app)



class PackageTests(unittest.TestCase):
	"""What differs in the dashboard in Umbraco: through the package to Harbor, in both languages"""
	PLUGIN = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"

	def test_the_dashboard_asks_harbor_through_the_package(self):
		dashboard = (self.PLUGIN / "dashboard.js").read_text()
		self.assertIn("this.#call(`diff?destination=${encodeURIComponent(destination.id)}&what=${what}`)", dashboard)
		# changes.js by the address the package loads it with: one module, its element defined once
		self.assertIn('new URL("./changes.js" + new URL(import.meta.url).search, import.meta.url).href', dashboard)
		self.assertIn('if (!customElements.get("vns-harbor-changes"))', (self.PLUGIN / "changes.js").read_text())
		# In a dialog, as Harbor shows it; Esc in a file goes back to the list
		self.assertIn('<dialog class="modal diff-modal" aria-labelledby="diff-title" @close=${() => { this._diff = null; }} @cancel=${(event) => this.#diffCancel(event)}>', dashboard)
		# A sync in a dialog of the same kind, which Esc does not close while it runs
		self.assertIn('<dialog class="modal task-modal" aria-labelledby="task-title" @close=${() => this.#close()}', dashboard)
		self.assertIn("@cancel=${(event) => { if (this._task?.running) event.preventDefault(); }}", dashboard)
		# Every sync asked first, never started by a slip; settings in red (they delete there)
		self.assertIn("if (!(await this.#confirmSync(destination, kinds, title))) return;", dashboard)
		self.assertIn('color: kinds.includes("settings") ? "danger" : "positive",', dashboard)
		# Harbor's: that destination alone chosen in the Sync dialog, and sent
		app_js = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("for (const choice of syncChoices()) choice.checked = choice === input;", app_js)
		self.assertIn("syncForm.requestSubmit();", app_js)
		# Synced from What differs, through the same confirmation
		self.assertIn("this.#closeDiff();\n\t\t\tthis.#sync(destination, what);", dashboard)
		# One of the card's buttons, with them
		self.assertIn('<div class="actions">${this.#diffButton(destination)}${mine.settings || kinds ? this.#buttons(mine, kinds) : nothing}</div>', dashboard)
		controller = (ROOT / "nuget/HarborApiController.cs").read_text()
		self.assertIn('[HttpGet("diff")]', controller)
		self.assertIn('"sync-diff/file?" + query + "&path=" + Uri.EscapeDataString(path)', controller)
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn('@harbor_user_route("sync-diff")', app)
		self.assertIn('@harbor_user_route("sync-diff/file")', app)

	def test_its_texts_in_both_languages(self):
		import re
		dashboard = (self.PLUGIN / "dashboard.js").read_text()
		used = set(re.findall(r'#t\("(\w+)"', dashboard)) - {"kind_", "type_", "by_", "tab_"}
		# Each type a group, by its name in both languages
		used |= {f"type_{key}" for key in re.findall(r'\["(\w+)", "icon-[\w-]+"\]', dashboard[dashboard.index("const DIFF_TYPES"):dashboard.index("const diffName")])}
		used.add("type_templateSettings")
		for lang in ("en.js", "da.js"):
			keys = set(re.findall(r"^\t\t(\w+):", (self.PLUGIN / "lang" / lang).read_text(), re.M))
			self.assertEqual(used - keys, set(), lang)

	def test_usync_is_shown_by_what_it_is(self):
		"""uSync's folders and keys say nothing to someone who edits the site: a document type by its name and kind"""
		self.assertIn('const diffName = (file, t) => file.kind ? [file.name || file.path.split("/").pop(), file.type === "template" ? t("type_templateSettings") : ""]', (self.PLUGIN / "dashboard.js").read_text())
		self.assertIn('const syncDiffName = (file) => file.kind ? [file.name || file.path.split("/").pop(), file.type === "template" ? "Template settings" : ""]', (ROOT / "admin/static/app.js").read_text())
		# Each row by its own kind's icon, never a pencil (it says edit): the state is in its colour and pill
		dashboard = (self.PLUGIN / "dashboard.js").read_text()
		self.assertNotIn("icon-edit", dashboard)
		self.assertNotIn("icon-edit", (self.PLUGIN / "changes.js").read_text())
		self.assertIn('<span class="state-icon" aria-hidden="true"><uui-icon name=${where.icon}></uui-icon></span>', (self.PLUGIN / "changes.js").read_text())
		# Grouped by what each is, in both
		self.assertIn('const SYNC_DIFF_TYPES = [["template", "Templates"]', (ROOT / "admin/static/app.js").read_text())


if __name__ == "__main__":
	unittest.main()


class ChangesListTests(unittest.TestCase):
	"""Harbor's Changes as Umbraco's has it: by the path where the site runs (no _publish/), an Umbraco site's files
	grouped as its Settings has them"""

	def where(self, path, kind="umbraco", running="_publish/"):
		import json
		import shutil
		import subprocess
		if not shutil.which("node"):
			self.skipTest("node is not installed")
		app_js = (ROOT / "admin/static/app.js").read_text()
		code = app_js[app_js.index("const CHANGES_KINDS"):app_js.index("function changesSnapshotLabel")]
		view = {"site": {"kind": kind}, "running": running}
		out = subprocess.run(["node", "-e", f"{code}\nconsole.log(JSON.stringify(changesWhere({json.dumps(view)}, {json.dumps(path)})))"],
			capture_output=True, text=True, check=True).stdout
		return json.loads(out)

	def test_a_template_in_publish_is_a_template_by_its_name(self):
		self.assertEqual(self.where("_publish/Views/ROOT.cshtml"), {"kind": "templates", "name": "ROOT", "shown": "Views/ROOT.cshtml"})

	def test_partial_views_scripts_and_others(self):
		self.assertEqual(self.where("_publish/Views/Partials/singleblock/default.cshtml")["kind"], "partialViews")
		self.assertEqual(self.where("_publish/wwwroot/css/site.css")["kind"], "stylesheets")
		self.assertEqual(self.where("site.csproj"), {"kind": "other", "name": "site.csproj", "shown": "site.csproj"})

	def test_history_under_what_changed_is_folded_away(self):
		"""Its files, open under the changes, looked like more of them. Opened by the user, it is still open back from a file"""
		draw = (ROOT / "admin/static/app.js").read_text()
		draw = draw[draw.index("function changesDraw"):draw.index("const historyCall")]
		self.assertIn('rows.length ? [el("details", { className: "changes-earlier changes-past", open: Boolean(view.earlierOpen)', draw)
		self.assertIn("view.earlierOpen = event.currentTarget.open", draw)
		self.assertIn("] : groupRows(earlier)", draw)

	def test_the_sync_dialog_has_its_history(self):
		"""Each sync opens to the files it changed, asked for with the access the Sync dialog itself needs"""
		app_js = (ROOT / "admin/static/app.js").read_text()
		recent = app_js[app_js.index("function renderSyncRecent()"):app_js.index("function syncKindsSaid")]
		# One way in, not a list and a button for the same
		self.assertEqual(recent.count("openSyncHistory("), 1)
		self.assertNotIn('el("table"', recent)
		app = (ROOT / "admin/app.py").read_text()
		route = app[app.index("def sync_files(site):"):app.index('@app.route("/api/sites/<site>/sync-status")')]
		self.assertLess(route.index("access.can(me(), site, source"), route.index("history.files_of("))
		# Cleared by an administrator alone; what is cleared is in no list, Umbraco's neither
		route = app[app.index("def sync_history_clear(site):"):app.index('@app.route("/api/sites/<site>/sync-status")')]
		self.assertLess(route.index("require_admin()"), route.index("history.clear("))
		listed = app[app.index("def recent_syncs("):app.index("def harbor_api_setup(")]
		self.assertIn('if entry.get("cleared") or', listed)

	def test_the_button_says_what_it_said_last_at_once(self):
		"""It said Changes on every draw and turned into History once the server had answered"""
		import shutil
		import subprocess
		if not shutil.which("node"):
			self.skipTest("node is not installed")
		app_js = (ROOT / "admin/static/app.js").read_text()
		code = app_js[app_js.index('const CHANGES_KNOWN'):app_js.index("// Esc in a file's versions goes back to the list")]
		script = """
const store = {}, localStorage = { getItem: (key) => store[key], setItem: (key, value) => { store[key] = value; } };
const userServerOf = () => "", serverContext = "", changesKey = (env) => env.key, el = () => ({});
const made = () => ({ text: "Changes", querySelector: () => null, append() {} });
const changesLabel = (button, count, history) => { button.text = !count && history ? "History" : "Changes"; };
let answer;
const api = () => new Promise((resolve) => { answer = resolve; });
""" + code + """
(async () => {
	const said = [], site = { name: "shop" }, tick = () => new Promise((resolve) => setImmediate(resolve));
	for (let round = 0; round < 2; round++) {
		const button = made();
		changesCount(site, { key: "main" }, button);
		await tick();
		said.push(button.text);
		answer({ count: 0, history: true });
		await tick();
		said.push(button.text);
	}
	console.log(said.join(" "));
})();"""
		self.assertEqual(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout.strip(), "Changes History History History")

	def test_no_button_where_there_is_nothing_to_see(self):
		"""Changes opened an empty window (Nothing has changed) where no file had changed and no version was kept"""
		import shutil
		import subprocess
		if not shutil.which("node"):
			self.skipTest("node is not installed")
		app_js = (ROOT / "admin/static/app.js").read_text()
		code = app_js[app_js.index('const CHANGES_KNOWN'):app_js.index("// Esc in a file's versions goes back to the list")]
		script = """
const store = {}, localStorage = { getItem: (key) => store[key], setItem: (key, value) => { store[key] = value; } };
const userServerOf = () => "", serverContext = "", changesKey = (env) => env.key, el = () => ({});
const made = () => ({ hidden: false, querySelector: () => null, append() {} });
const changesLabel = () => {};
const answers = [{ count: 0, history: false }, { count: 2, history: false }, { count: 0, history: true }];
const api = async () => answers.shift();
""" + code + """
(async () => {
	const said = [];
	for (const name of ["empty", "changed", "kept"]) {
		const button = made();
		const asked = changesCount({ name }, { key: "main" }, button);
		said.push(button.hidden);
		await asked;
		said.push(button.hidden);
	}
	console.log(said.join(" "));
})();"""
		self.assertEqual(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout.strip(),
		                 "true true true false true false")

	def test_back_from_a_file_is_where_the_list_was_left(self):
		"""The list went to its top each time: the next file had to be scrolled to again"""
		import shutil
		import subprocess
		if not shutil.which("node"):
			self.skipTest("node is not installed")
		app_js = (ROOT / "admin/static/app.js").read_text()
		code = app_js[app_js.index("function changesLeaveList"):app_js.index("async function openSyncDiff")]
		script = """
const body = { scrollTop: 420 }, classes = new Set(), view = {};
const $ = () => body, changesDialog = { classList: { contains: (name) => classes.has(name) } };
""" + code + """
changesLeaveList(view);
classes.add("comparing"); body.scrollTop = 0;
changesLeaveList(view);
changesReturnToList(view);
console.log(body.scrollTop);"""
		self.assertEqual(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout.strip(), "420")
		for name in ("async function syncDiffFile", "async function changesCompare"):
			opened = app_js[app_js.index(name):]
			self.assertLess(opened.index("changesLeaveList(view)"), opened.index('classList.add("comparing")'))
		# Every way back, Esc's too, as it calls the same
		backs = [line for line in app_js.splitlines() if "view.back = () =>" in line]
		self.assertEqual(len(backs), 3)
		self.assertTrue(all("changesReturnToList(view)" in line for line in backs), backs)
		dashboard = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/dashboard.js").read_text()
		self.assertEqual(dashboard.count("this._diff = { ...this._diff, file: null }"), 1, "only through #backToFiles")

	def test_not_umbraco_is_not_grouped(self):
		self.assertEqual(self.where("Views/ROOT.cshtml", kind="csharp", running=""), {"kind": "other", "name": "ROOT.cshtml", "shown": "Views/ROOT.cshtml"})

	def test_the_answer_says_where_it_runs(self):
		self.assertIn('running = "_publish/" if os.path.isdir(os.path.join(folder, "_publish")) else ""', (ROOT / "admin/app.py").read_text())


class UmbracoFileDialogTests(unittest.TestCase):
	def test_a_file_opens_in_a_dialog_over_the_list(self):
		changes = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/changes.js").read_text()
		self.assertIn('<dialog class="modal file-modal ${file.state}"', changes)
		self.assertIn("if (dialog && !dialog.open) dialog.showModal();", changes)
		# Closed (Esc, Close, Accept) it is the list again
		self.assertIn("@close=${() => { this._file = null; }}", changes)
		self.assertIn("else body = this.#list(changes);", changes)
		# One action at its foot for the version chosen: Roll back for an older one, else Accept (Now, listed)
		head = changes[changes.index('<header class="modal-head">'):changes.index("</header>")]
		self.assertNotIn("this.#rollback(chosen)", head)
		foot = changes[changes.index('<footer class="modal-foot">'):changes.index("</footer>")]
		self.assertLess(foot.index("this.#rollback(chosen)"), foot.index("this.#accept()"))
		self.assertIn("const canRollback = Boolean(chosen?.id) && this._accepts;", changes)
		# Now always on top, as Harbor shows it
		self.assertIn('[{ ...older[0], id: "", same: true }, ...older.slice(1)]', changes)
		for lang in ("en.js", "da.js"):
			self.assertIn("changes_close:", (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/lang" / lang).read_text())


class HistoryTests(unittest.TestCase):
	"""Accepted (in Umbraco at once, say) is not gone: with nothing changed its button is History, listing every file with
	earlier versions to look at, roll back and clear"""

	def test_the_answer_has_the_kept_files_and_the_count_says_history(self):
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn("kept = site_history.kept_files(folder) if since == start else []", app)
		self.assertIn("return jsonify(count=count, history=bool(count or site_history.kept_files(folder)))", app)

	def test_history_lists_them_and_accept_all_closes(self):
		app_js = (ROOT / "admin/static/app.js").read_text()
		self.assertIn('text.textContent = kept ? "History" : "Changes";', app_js)
		self.assertIn('${count || !history.length ? "Changes" : "History"}', app_js)
		self.assertIn("changesCompare(view, { ...file, state: \"modified\" })", app_js)
		# Grouped by kind as the changes are (Templates, Partial views …)
		self.assertIn("] : groupRows(earlier)", app_js)
		# Its button stays History when it is opened: what is kept is known before the buttons are counted again
		load = app_js[app_js.index("async function changesLoad"):app_js.index("function changesSnapshotLabel")]
		self.assertLess(load.index("view.kept = data.kept || [];"), load.index("changesRecount(view);"))
		accept = app_js[app_js.index("async function changesAccept"):app_js.index("// Changes while something changed")]
		self.assertIn("changesDialog.close();", accept)


class UmbracoDialogFootTests(unittest.TestCase):
	def test_close_is_at_the_left_in_both(self):
		plugin = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
		# Close alone pushed left: with a file shown (no Close) the Sync buttons stay at the right
		self.assertIn(".modal-foot > uui-button.close { margin-right: auto; }", (plugin / "dashboard.js").read_text())
		self.assertIn(".modal-foot uui-button:first-child { margin-right: auto; }", (plugin / "changes.js").read_text())


class UmbracoDiffCloseTests(unittest.TestCase):
	def test_a_file_has_back_and_no_close(self):
		"""In a file: Back above it (and Esc) to the list; Close only with the list, where it closes the dialog"""
		dashboard = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/dashboard.js").read_text()
		# Nor Sync: it would read as syncing this file alone
		self.assertIn('${diff.file ? nothing : html`<footer class="modal-foot"><uui-button look="secondary" class="close"', dashboard)
		self.assertIn('label=${this.#t("changes_back")}', dashboard[dashboard.index("#diffFile(file) {"):])


class UmbracoSentTests(unittest.TestCase):
	def test_a_sync_lists_what_it_sent_as_what_differs_did(self):
		"""After a sync its dialog said uSync imports at start (not so since the package imports): it lists the files sent,
		asked before it started, in What differs' order, as a report under its steps"""
		plugin = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
		dashboard = (plugin / "dashboard.js").read_text()
		sync = dashboard[dashboard.index("	async #sync("):dashboard.index("	async #differences(")]
		self.assertLess(sync.index("this.#differences(destination, kinds)"), sync.index('this.#call("sync"'))
		self.assertIn("task.sent ? this.#sentView(task.sent)", dashboard)
		# A report: lines with checks, as the steps; nothing that looks clickable, and it still closes by itself
		self.assertIn('<ul class="steps sent">', dashboard)
		# Under each kind's name, as Settings' tree has them
		self.assertIn('<div class="sent-kind" style="--i:${at}">${this.#t("type_" + type)}</div>', dashboard)
		# Each line in turn, checked as it comes; none where motion is to be reduced
		self.assertIn('<li style="--i:${at++}"><uui-icon name="icon-check">', dashboard)
		self.assertIn("@media (prefers-reduced-motion: reduce)", dashboard)
		self.assertNotIn('class="diff-row sent', dashboard)
		self.assertIn("if (!this._task.failed && !this._task.steps.some((step) => step.type === \"warn\")) this.#startClosing();", sync)
		self.assertNotIn("importsOnStart", dashboard)
		for lang in ("en.js", "da.js"):
			text = (plugin / "lang" / lang).read_text()
			self.assertIn("sentTitle:", text)
			self.assertIn("sentNone:", text)


class UmbracoAcceptAllTests(unittest.TestCase):
	def test_accept_all_is_asked_and_accepts_each_file_listed(self):
		plugin = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
		changes = (plugin / "changes.js").read_text()
		accept = changes[changes.index("async #acceptAll()"):changes.index("async #rollback(")]
		self.assertIn('color: "positive"', accept)
		self.assertIn('this.#call("/accept", { method: "POST", body: JSON.stringify({ path: file.path }) })', accept)
		self.assertIn("@click=${() => this.#acceptAll()}", changes)
		for lang in ("en.js", "da.js"):
			text = (plugin / "lang" / lang).read_text()
			for key in ("acceptAll", "acceptAllHint", "acceptAllTitle", "acceptAllText", "acceptedAll", "acceptAllDone"):
				self.assertIn(f"changes_{key}:", text, lang)


class ExcludeFileTests(unittest.TestCase):
	def test_a_files_versions_have_exclude_for_an_administrator(self):
		app_js = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("const exclude = currentUser.admin && !view.sync ? changesExcludeFile(view, file) : null;", app_js)
		one = app_js[app_js.index("function changesExcludeFile"):app_js.index("// The folder's history cleared, asked as Settings")]
		# By its path where the site runs, kept once, the others kept
		self.assertIn("const shown = changesWhere(view, file.path).shown;", one)
		self.assertIn("calls.save([...excludes.filter((line) => line !== shown), shown])", one)
		# A small link after its path, not a button beside Roll back
		self.assertIn('className: "meta-action changes-exclude", textContent: "Exclude…"', one)


class HarborDiffFileTests(unittest.TestCase):
	def test_sync_goes_at_once_when_a_file_is_opened(self):
		"""Sync to … stayed until the file was read: the foot is the file's (Close, back) before it is asked for, and
		going back while it is read leaves the list as it is"""
		app_js = (ROOT / "admin/static/app.js").read_text()
		one = app_js[app_js.index("async function syncDiffFile"):]
		self.assertLess(one.index('$("#changes-actions").replaceChildren('), one.index("const data = await api("))
		self.assertIn("if (changesView !== view || view.opened !== opened) return;", one)


class UmbracoStepChecksTests(unittest.TestCase):
	def test_every_check_has_one_size(self):
		"""A step of two lines squeezed its check to a mini one, and the synced files had smaller ones"""
		dashboard = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/dashboard.js").read_text()
		self.assertIn(".steps li > uui-icon, .steps li > uui-loader-circle { flex: none; width: 16px; height: 16px;", dashboard)
		self.assertNotIn(".steps.sent li uui-icon { font-size:", dashboard)


class HistoryFootTests(unittest.TestCase):
	def test_exclude_is_in_history_alone_not_among_changes(self):
		"""Its foot had it among the changes, in the way there: now only in the header where nothing has changed"""
		app_js = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("!view.settings && !count && history.length ? [changesExcludeButton(view, history)] : []", app_js)
		self.assertEqual(app_js.count("changesExcludeButton("), 2)


class PrintsKeptTests(unittest.TestCase):
	def test_what_a_site_has_is_read_again_within_seconds(self):
		"""Content saved on staging took up to a minute to show as waiting for a sync: what a site has was kept 30
		seconds. Kept a few now (reading it takes a hundredth of a second)"""
		calls = []

		class Path:
			def __init__(self, path):
				self.path = path

			def is_dir(self):
				return True

		class System:
			def path(self, path):
				return Path(path)

		class History:
			@staticmethod
			def local_folder(system, site, site_id):
				return "/var/www/shop"

			@staticmethod
			def fingerprints(path):
				calls.append(1)
				return {"content": str(len(calls))}

		clock = [1000.0]
		ns = lifted({"current_prints"}, time=mock.Mock(monotonic=lambda: clock[0]), threading=threading, SYNC_PRINTS={}, SYNC_PRINTS_LOCK=threading.Lock(), SYNC_PRINTS_KEPT=3)
		modules = {"harbor.core.system": mock.Mock(System=System), "harbor.environments": mock.Mock(history=History),
				   "harbor.environments.history": History, "harbor.sites.actions": mock.Mock(site_named=lambda system, name: name)}
		with mock.patch.dict(sys.modules, modules):
			self.assertEqual(ns["current_prints"]("shop", "staging"), {"content": "1"})
			clock[0] += 1
			self.assertEqual(ns["current_prints"]("shop", "staging"), {"content": "1"}, "asked at once: kept")
			clock[0] += 3
			self.assertEqual(ns["current_prints"]("shop", "staging"), {"content": "2"}, "a few seconds on: read again")
		self.assertIn("SYNC_PRINTS_KEPT = 3", (ROOT / "admin/app.py").read_text())


class SettingsHistoryButtonTests(unittest.TestCase):
	def test_history_only_where_it_lists_something(self):
		"""Settings, Changes said History by the snapshots, and History then listed nothing (a publish's snapshot alone)
		and the button turned Changes: it goes by the files History lists, as Harbor counts them"""
		app = (ROOT / "admin/app.py").read_text()
		self.assertIn('"kept": len(site_history.kept_files(folder)) if site_history.count(folder) > 1 else 0}', app)
		app_js = (ROOT / "admin/static/app.js").read_text()
		self.assertIn("if (folder && on && (folder.changed > 0 || kept > 0)) {", app_js)
		self.assertIn("changesLabel(button, folder.changed, kept > 0);", app_js)
		# An environment on another server too, by what its server says: History there without changes
		self.assertIn("if (remote && env.harbor && env.folder && (env.changes || env.kept)) {", app_js)
		self.assertIn("changesLabel(button, env.changes, env.kept > 0);", app_js)
		self.assertIn("changesOpen({ env: { ...env, changes: changedThere, kept: keptThere }, folder: null }, on, true)", app_js)

class CountAnewTests(unittest.TestCase):
	def test_what_differs_counts_anew_where_it_is_opened(self):
		app = (ROOT / "admin/app.py").read_text()
		for route in ("def harbor_api_sync_diff", "def sync_diff(site)"):
			body = app.split(route, 1)[1].split("\n@app.route", 1)[0]
			self.assertIn("sync_same_forget(named.name, source, destination)", body)
		source = (ROOT / "admin/static/app.js").read_text()
		body = source.split("async function openSyncDiff(", 1)[1].split("\nasync function syncDiffFile(", 1)[0]
		self.assertIn("/sync-status?", body)
		self.assertIn("applySyncStatus()", body)
