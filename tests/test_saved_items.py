"""harbor/environments/saved.py: who last changed each item in Umbraco, shown in What differs and taken along by a sync"""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "lib"))

from harbor.environments import saved  # noqa: E402
import site_history  # noqa: E402

PAGE, TYPE, OTHER = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", "33333333-3333-3333-3333-333333333333")


class Fake:
	def __init__(self, root):
		self.root = root

	def path(self, path):
		return Path(self.root, str(path).lstrip("/"))


def told(key, kind="content", who="Jane Doe", what="saved", **more):
	return {"id": key, "kind": kind, "what": what, "who": who, **more}


class SavedTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.folder = Path(folder.name)
		self.system = Fake(self.folder)

	def test_the_newest_is_kept_by_key(self):
		saved.record(self.system, "shop", "main", [told(PAGE.upper()), told(PAGE, what="published")], now=100)
		self.assertEqual(saved.of(self.system, "shop", "main"), {PAGE: {"who": "Jane Doe", "at": 100, "what": "published", "kind": "content"}})
		self.assertEqual(saved.of(self.system, "shop", "test"), {})

	def test_what_is_not_an_item_is_not_taken(self):
		bad = [told("../x"), told(PAGE, kind="x"), told(PAGE, what="x"), told(PAGE, who=" \n"), {"id": PAGE}, "x", told(PAGE, who=None)]
		self.assertEqual(saved.record(self.system, "shop", "main", bad), 0)
		saved.record(self.system, "shop", "main", [told(PAGE, "media", file="/media/../../etc/passwd")])
		self.assertEqual(list(saved.of(self.system, "shop", "main")), [PAGE])

	def test_a_file_by_its_item(self):
		self.assertEqual(saved.file_id("uSync/v18/Content/a.config", f'﻿<?xml version="1.0"?>\n<Content Key="{PAGE}" Alias="Home">'.encode()), PAGE)
		self.assertEqual(saved.file_id("uSync/v18/DataTypes/a.config", f'<Empty Key="{TYPE}" Alias="x" Change="Delete" />'.encode()), TYPE)
		self.assertEqual(saved.file_id("uSync/v18/Languages/da.config", f'<Language Key="{TYPE}" Alias="da-DK" Level="0">'.encode()), "language:da-dk")
		self.assertEqual(saved.file_id("wwwroot/media/ab/logo.png", b""), "file:wwwroot/media/ab/logo.png")
		self.assertEqual(saved.file_id("Views/Home.cshtml", b"x"), "")

	def test_a_sync_takes_the_names_along(self):
		source = self.folder / "source"
		(source / "uSync/v18/Content").mkdir(parents=True)
		(source / "uSync/v18/Content/a.config").write_text(f'<Content Key="{PAGE}" Alias="Home">')
		saved.record(self.system, "shop", "main", [told(TYPE, "settings"), told(PAGE)], now=100)
		saved.record(self.system, "shop", "test", [told(OTHER, "settings", "Bo"), told(OTHER.replace("3", "4"), who="Bo"), told(PAGE, who="Bo")], now=200)
		saved.synced(self.system, "shop", "main", "test", ["settings"], source)
		found = saved.of(self.system, "shop", "test")
		self.assertEqual({key: item["who"] for key, item in found.items()}, {TYPE: "Jane Doe", OTHER.replace("3", "4"): "Bo", PAGE: "Bo"})
		# Data is merged: what the source does not have stays by who made it there
		saved.synced(self.system, "shop", "main", "test", ["content"], source)
		found = saved.of(self.system, "shop", "test")
		self.assertEqual((found[PAGE]["who"], found[OTHER.replace("3", "4")]["who"]), ("Jane Doe", "Bo"))

	def test_each_file_is_told_by_whom(self):
		files = saved.told([{"path": "uSync/v18/Content/a.config", "id": PAGE}, {"path": "Views/Home.cshtml", "id": ""}, {"path": "Views/B.cshtml", "id": ""}],
			{PAGE: {"who": "Jane Doe", "at": 1, "what": "saved", "kind": "content"}}, {"Views/Home.cshtml": {"who": "", "at": 2, "what": "publish"}})
		self.assertEqual(files, [{"path": "uSync/v18/Content/a.config", "by": {"who": "Jane Doe", "at": 1, "what": "saved"}},
			{"path": "Views/Home.cshtml", "by": {"who": "", "at": 2, "what": "publish"}}, {"path": "Views/B.cshtml"}])


@unittest.skipUnless(shutil.which("git"), "Needs git")
class LastChangesTests(unittest.TestCase):
	def test_the_newest_change_of_each_file_in_a_published_folder(self):
		with tempfile.TemporaryDirectory() as folder, mock.patch.object(site_history, "HISTORY", folder + "/history"), \
				mock.patch.object(site_history, "SETTINGS", folder + "/history.json"):
			site = Path(folder, "site")
			views = site / "_publish/Views"
			views.mkdir(parents=True)
			for name in ("A", "B", "C [1]"):
				(views / f"{name}.cshtml").write_text("1")
			site_history.ensure(str(site))
			(views / "A.cshtml").write_text("2")
			site_history.snapshot(str(site), "umbraco:Jane Doe")
			(views / "C [1].cshtml").write_text("2")
			site_history.snapshot(str(site), "publish-after")
			found = site_history.last_changes(str(site / "_publish"), ["Views/A.cshtml", "Views/B.cshtml", "Views/C [1].cshtml"])
			self.assertEqual({path: (item["who"], item["what"]) for path, item in found.items()},
				{"Views/A.cshtml": ("Jane Doe", "saved"), "Views/C [1].cshtml": ("", "publish")})
			self.assertEqual(site_history.last_changes(str(Path(folder)), ["x"]), {})


class PackageTests(unittest.TestCase):
	def test_it_tells_only_what_a_user_did_and_never_waits(self):
		items = (ROOT / "nuget/HarborItems.cs").read_text()
		self.assertIn('"/api/harbor/v1/saved-items"', items)
		self.assertIn("if (string.IsNullOrEmpty(who)) {\n\t\t\treturn;", items)
		self.assertIn("_ = System.Threading.Tasks.Task.Run(() => Send(connection));", items)
		self.assertIn("HarborItems.Register(builder);", (ROOT / "nuget/HarborComposer.cs").read_text())

	def test_the_sync_tab_is_there_before_harbor_answers(self):
		condition = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/condition.js").read_text()
		self.assertLess(condition.index("this.permitted = !wasHidden();"), condition.index("this.consumeContext("))
		self.assertIn("keepHidden(Boolean(nothing));", condition)

	def test_changes_does_not_say_when_the_history_started(self):
		changes = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/changes.js").read_text()
		self.assertIn('const base = changes.base?.reason === "start" ? null : changes.base;', changes)
		self.assertIn('version.state === "added" && version.reason !== "start"', changes)

	def test_the_name_says_why_it_is_there(self):
		self.assertIn('text: who ? `${said} by ${who}` : said', (ROOT / "admin/static/app.js").read_text())
		self.assertIn('const text = who ? this.#t("changes_by", said, who) : said;', (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/dashboard.js").read_text())

	def test_a_files_arrow_goes_the_way_the_sync_does(self):
		self.assertIn("Sync ${view.from} → ${view.to}`", (ROOT / "admin/static/app.js").read_text())

	def test_the_scrollbars_are_seen(self):
		for name in ("dashboard.js", "changes.js"):
			self.assertIn("scrollbar-color: #8c8c96", (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor" / name).read_text())

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_a_diff_has_only_the_line_numbers_there_are(self):
		changes = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/changes.js").read_text()
		columns = changes[changes.index("export function diffColumns"):].split("\n}\n", 1)[0].replace("export ", "") + "\n}\n"
		run = columns + """const seen = (lines) => { const { before, after, grid } = diffColumns(lines); return [before, after, grid]; };
			console.log(JSON.stringify([seen([["+", "a", null, 1]]), seen([["-", "a", 1, null]]), seen([["fold", 99], ["-", "a", 100, null], ["+", "b", null, 100]])]));"""
		found = json.loads(subprocess.run(["node", "-e", run], capture_output=True, text=True, check=True).stdout)
		self.assertEqual(found, [[False, True, "grid-template-columns:calc(2ch + 16px) 20px auto"], [True, False, "grid-template-columns:calc(2ch + 16px) 20px auto"],
			[True, True, "grid-template-columns:calc(3ch + 16px) calc(3ch + 16px) 20px auto"]])

	def test_history_has_a_tab_of_its_own_over_the_dialogs_of_both(self):
		plugin = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
		dashboard = (plugin / "dashboard.js").read_text()
		self.assertIn('this._tab === "history" ? this.#history(site.recent || [])', dashboard)
		# Its own tabs: uui-tab's pale mark and colours under the pointer cannot be changed from here
		self.assertNotIn("<uui-tab", dashboard)
		self.assertIn('role="tab" aria-selected=', dashboard)
		self.assertIn("recent_syncs(site, source, count=50)", (ROOT / "admin/app.py").read_text())
		for lang in ("en.js", "da.js"):
			for key in ("tab_sync", "tab_history"):
				self.assertIn(f"\t\t{key}:", (plugin / "lang" / lang).read_text())

	@unittest.skipUnless(shutil.which("node"), "Needs node")
	def test_one_what_differs_for_all_only_where_they_differ_in_the_same(self):
		dashboard = (ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor/dashboard.js").read_text()
		lift = lambda name: dashboard[dashboard.index(f"\t{name}("):].split("\n\t}\n", 1)[0] + "\n\t}\n"  # noqa: E731
		run = "class D { #t(key) { return key; } #kind(kind) { return kind; }\n" + lift("#shared") + lift("#current") + """
			ask(settings, data) { const found = this.#shared(settings, data); return found && [found.settings, found.data, found.only, found.count]; } }
			const d = new D();
			const env = (id, settings, content, media) => ({ id, data: ["content", "media"], history: { settings, content, media } });
			const n = (differs, print) => ({ last: { ok: true }, changed: true, differs, differs_print: print });
			const current = { last: { ok: true }, changed: false };
			const a = env("a", n(2, "x"), n(1, "c"), current), b = env("b", n(2, "x"), n(1, "c"), current), c = env("c", n(2, "y"), n(1, "c"), current), w = env("w", n(null, ""), n(1, "c"), current);
			console.log(JSON.stringify([d.ask([a, b], []), d.ask([a, b], [a, b]), d.ask([a, c], []), d.ask([a, c], [a, c]), d.ask([w, w], []), d.ask([a], [])]));"""
		found = json.loads(subprocess.run(["node", "-e", run], capture_output=True, text=True, check=True).stdout)
		both = ["content", "media"]
		self.assertEqual(found, [[True, [], "", 2], [True, both, "", 3], None, [False, both, "data", 1], None, None])

	def test_both_lists_show_it(self):
		self.assertIn('className: "sync-diff-by"', (ROOT / "admin/static/app.js").read_text())
		plugin = ROOT / "nuget/wwwroot/App_Plugins/VNS.Harbor"
		self.assertIn('class="diff-by"', (plugin / "dashboard.js").read_text())
		for lang in ("en.js", "da.js"):
			for what in (*saved.WHATS, "publish", "synced", "changed"):
				self.assertIn(f"\t\tby_{what}:", (plugin / "lang" / lang).read_text())


if __name__ == "__main__":
	unittest.main()
