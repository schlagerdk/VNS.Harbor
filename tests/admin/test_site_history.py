"""A site's history (phase 19): changes seen whoever made them, rolled back file by file, logs and builds left out"""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
import site_history  # noqa: E402


@unittest.skipUnless(shutil.which("git"), "Needs git")
class SiteHistoryTests(unittest.TestCase):
	def setUp(self):
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		self.old = site_history.HISTORY
		site_history.HISTORY = os.path.join(self.tmp.name, "history")
		self.addCleanup(setattr, site_history, "HISTORY", self.old)
		# Its settings too (a list for every site): never the server's own, where the tests run there
		self.addCleanup(setattr, site_history, "SETTINGS", site_history.SETTINGS)
		site_history.SETTINGS = os.path.join(self.tmp.name, "history-settings.json")
		self.site = Path(self.tmp.name, "www", "shop.example.com")
		(self.site / "Views").mkdir(parents=True)
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Hello</h1>\n")
		(self.site / "appsettings.json").write_text('{"a": 1}\n')
		(self.site / "umbraco" / "Logs").mkdir(parents=True)
		(self.site / "umbraco" / "Logs" / "log.json").write_text("x")
		(self.site / "bin").mkdir()
		(self.site / "bin" / "shop.dll").write_bytes(b"\0dll")

	def leave_out(self, *paths):
		site_history.set_site_excludes("shop", list(paths))
		site_history.ensure(self.site, own=site_history.site_excludes("shop"))

	def test_left_out_is_not_a_version_to_roll_back_to(self):
		"""A project file left out (Exclude…) and taken in again had a version Left out by the site, deleted, and Roll
		back… to it removed the file from the disk"""
		home, path = self.site / "Views" / "Home.cshtml", "Views/Home.cshtml"
		site_history.ensure(self.site)
		home.write_text("<h1>Hello</h1>\n<p>One</p>\n")
		site_history.snapshot(self.site, "auto")
		self.leave_out(path)
		out = site_history.snapshots(self.site)[0]
		self.assertEqual(out["reason"], "exclude")
		self.leave_out()
		# As it was: nothing new, and no version more
		self.assertEqual([item["reason"] for item in site_history.versions(self.site, path)], ["auto", "start"])
		site_history.snapshot(self.site, "auto")
		self.assertEqual([item["reason"] for item in site_history.versions(self.site, path)], ["auto", "start"])
		self.assertEqual(site_history.kept_files(self.site), [{"path": path, "versions": 1}])
		home.write_text("<h1>Hello</h1>\n<p>One</p>\n<p>Two</p>\n")
		self.assertEqual(site_history.compare(self.site, path, out["id"])["before"], "<h1>Hello</h1>\n<p>One</p>\n")
		# Asked for it all the same (an open page, Umbraco): what it was before it was left out, never removed
		self.assertEqual(site_history.rollback(self.site, path, out["id"]), "restored")
		self.assertEqual(home.read_text(), "<h1>Hello</h1>\n<p>One</p>\n")

	def test_changed_while_left_out_is_compared_with_the_version_before(self):
		home, path = self.site / "Views" / "Home.cshtml", "Views/Home.cshtml"
		site_history.ensure(self.site)
		self.leave_out(path)
		site_history.accept(self.site)
		home.write_text("<h1>Hello</h1>\n<p>Two</p>\n")
		# Still left out: what it is now is in no snapshot, so it is not written over
		with self.assertRaises(ValueError):
			site_history.rollback(self.site, path, site_history.snapshots(self.site)[-1]["id"])
		self.assertIn("Two", home.read_text())
		self.leave_out()
		now = site_history.versions(self.site, path)[0]
		self.assertEqual((now["said"], now["state"], now["added"], now["removed"]), ("Now", "modified", 1, 0))
		self.assertEqual([(item["path"], item["state"]) for item in site_history.changes(self.site)], [(path, "modified")])
		site_history.snapshot(self.site, "auto")
		newest = site_history.versions(self.site, path)[0]
		self.assertEqual((newest["reason"], newest["state"], newest["added"], newest["removed"]), ("auto", "modified", 1, 0))
		self.assertEqual(site_history.rollback(self.site, path), "restored")
		self.assertEqual(home.read_text(), "<h1>Hello</h1>\n")

	def test_a_file_new_or_deleted_on_the_site_is_still_so(self):
		"""Beside one left out: a new file rolled back is removed, a deleted one is made again"""
		site_history.ensure(self.site)
		self.leave_out("appsettings.json")
		(self.site / "Views" / "New.cshtml").write_text("new\n")
		(self.site / "Views" / "Home.cshtml").unlink()
		self.assertEqual({item["path"]: item["state"] for item in site_history.changes(self.site)},
			{"Views/New.cshtml": "added", "Views/Home.cshtml": "deleted"})
		self.assertEqual(site_history.rollback(self.site, "Views/New.cshtml"), "removed")
		self.assertEqual(site_history.rollback(self.site, "Views/Home.cshtml"), "made")

	def test_files_no_one_edits_are_left_out_without_starting_again(self):
		"""Uploads (pictures, PDFs) filled Changes: files no one edits are left out of every history by default, in any
		case, and one that held them goes on (a snapshot that takes them out), keeping the site's own list"""
		(self.site / "wwwroot").mkdir()
		(self.site / "wwwroot" / "logo.png").write_bytes(b"\x89PNG")
		self.assertTrue(site_history.ensure(self.site))
		self.assertEqual(site_history.git(self.site, "ls-files", "--", "wwwroot").stdout, "")
		(self.site / "wwwroot" / "Kontrakt.JPG").write_bytes(b"\xff\xd8")
		(self.site / "wwwroot" / "e-Boks.pdf").write_bytes(b"%PDF")
		(self.site / "wwwroot" / "site.css").write_text("a {}\n")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["wwwroot/site.css"])
		# One started before (no such list): what it held of them goes from its next snapshot on, as one of its own
		os.remove(os.path.join(site_history.git_dir(self.site), site_history.OWN_EXCLUDE))
		site_history.git(self.site, "config", "--unset", "core.excludesFile")
		site_history.snapshot(self.site, "auto")
		self.assertIn("wwwroot/e-Boks.pdf", site_history.git(self.site, "ls-files").stdout)
		site_history.ensure(self.site)
		self.assertEqual(site_history.git(self.site, "ls-files", "--", "*.pdf", "*.JPG", "*.png").stdout, "")
		self.assertEqual(site_history.snapshots(self.site)[0]["reason"], "exclude")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["wwwroot/site.css"])

	def test_a_sites_own_excludes_are_followed_without_starting_again(self):
		"""A site's uploads (people send it files) filled Changes: what its site leaves out is neither listed nor kept from
		then on, its history goes on, and it is kept by a night's ensure that does not know of it"""
		self.addCleanup(setattr, site_history, "SETTINGS", site_history.SETTINGS)
		site_history.SETTINGS = os.path.join(self.tmp.name, "history.json")
		uploads = self.site / "wwwroot" / "uploads" / "a1"
		uploads.mkdir(parents=True)
		(uploads / "old.json").write_text("old\n")
		site_history.ensure(self.site)
		(uploads / "old.json").write_text("changed\n")
		(uploads / "new.json").write_text("new\n")
		(self.site / "appsettings.json").write_text('{"a": 2}\n')
		self.assertEqual(site_history.set_site_excludes("shop", ["/wwwroot/uploads/", "", "wwwroot/uploads/"]), ["wwwroot/uploads/"])
		site_history.ensure(self.site, own=site_history.site_excludes("shop"))
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["exclude", "start"])
		# New ones are not kept; one in _publish's own wwwroot/uploads neither (any depth)
		(self.site / "_publish" / "wwwroot" / "uploads").mkdir(parents=True)
		(self.site / "_publish" / "wwwroot" / "uploads" / "x.json").write_text("x\n")
		(uploads / "third.json").write_text("3\n")
		site_history.snapshot(self.site, "auto")
		self.assertEqual(site_history.git(self.site, "ls-files", "--", "wwwroot/uploads", "_publish").stdout, "")
		self.assertEqual([item["path"] for item in site_history.kept_files(self.site)], ["appsettings.json"])
		# A night's ensure, which does not know of it, keeps it
		site_history.nightly({str(self.site): []})
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		self.assertEqual(site_history.git(self.site, "ls-files", "--", "wwwroot/uploads").stdout, "")
		# Taken away, they are seen again
		site_history.set_site_excludes("shop", [])
		site_history.ensure(self.site, own=site_history.site_excludes("shop"))
		self.assertIn("wwwroot/uploads/a1/third.json", [item["path"] for item in site_history.changes(self.site)])
		self.assertEqual(site_history.clean_excludes(["*.js, *.map", "/wwwroot/uploads/"]), ["*.js", "*.map", "wwwroot/uploads/"])
		shown = {kind["title"]: kind["items"] for kind in site_history.system_excludes()}
		self.assertIn("uSync/", shown["C# and Umbraco"])
		self.assertIn("umbraco/Data/", shown["C# and Umbraco"])
		self.assertIn("*.dll", shown["Files"])
		self.assertIn("*.pdf", shown["Documents"])
		# A list for every site: followed by each history, and shown with Harbor's own
		site_history.set_all_excludes(["*.js"])
		(self.site / "wwwroot" / "uploads" / "app.js").write_text("x\n")
		site_history.ensure(self.site, own=site_history.site_excludes("shop"))
		self.assertNotIn("wwwroot/uploads/app.js", [item["path"] for item in site_history.changes(self.site)])
		self.assertEqual({kind["title"]: kind["items"] for kind in site_history.system_excludes()}["Every site"], ["*.js"])
		site_history.set_all_excludes([])
		for wrong in (["../etc/"], ["!keep"], ["a\\b"]):
			with self.subTest(wrong), self.assertRaises(ValueError):
				site_history.clean_excludes(wrong)

	def test_one_files_history_cleared_the_others_kept(self):
		"""Clear history… on chosen files: their versions go from every snapshot (and are not listed as changed), a
		snapshot that changed only them goes, and the other files keep theirs"""
		site_history.ensure(self.site)
		home, settings = self.site / "Views" / "Home.cshtml", self.site / "appsettings.json"
		home.write_text("<h1>One</h1>\n")
		site_history.snapshot(self.site, "auto")
		home.write_text("<h1>Two</h1>\n")
		settings.write_text('{"a": 2}\n')
		site_history.snapshot(self.site, "auto")
		(self.site / "new.js").write_text("let a = 1;\n")
		site_history.accept(self.site, "new.js")
		# What only a publish made or changed (a build's schema file) is not listed, as Changes does not list it
		site_history.publishing(self.site, True)
		(self.site / "appsettings-schema.json").write_text("{}\n")
		site_history.publishing(self.site, False)
		site_history.publishing(self.site, True)
		(self.site / "appsettings-schema.json").write_text('{"v": 2}\n')
		site_history.publishing(self.site, False)
		home.write_text("<h1>Three</h1>\n")
		self.assertEqual(site_history.kept_files(self.site), [{"path": "appsettings.json", "versions": 1},
		                                                       {"path": "new.js", "versions": 1}, {"path": "Views/Home.cshtml", "versions": 2}])
		self.assertEqual(site_history.clear_files(self.site, ["Views/Home.cshtml"]), 1)
		# Home as it is now in every snapshot: no versions, not changed. appsettings keeps its own; new.js stays accepted
		self.assertEqual([item["reason"] for item in site_history.versions(self.site, "Views/Home.cshtml")], ["start"])
		self.assertEqual(site_history.compare(self.site, "Views/Home.cshtml", since=site_history.start(self.site))["before"], "<h1>Three</h1>\n")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		self.assertEqual([item["reason"] for item in site_history.versions(self.site, "appsettings.json")], ["auto", "start"])
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["publish-after", "publish-after", "accept-file", "auto", "start"])
		self.assertEqual([item["path"] for item in site_history.kept_files(self.site)], ["appsettings.json", "new.js"])
		# A file gone now is in no snapshot
		settings.unlink()
		site_history.clear_files(self.site, ["appsettings.json"])
		self.assertEqual(site_history.changes(self.site), [])
		self.assertEqual(site_history.git(self.site, "log", "--format=", "--name-only", "--all", "--", "appsettings.json").stdout.strip(), "")
		with self.assertRaises(ValueError):
			site_history.clear_files(self.site, ["../other"])

	def test_any_change_is_seen_and_rolled_back_file_by_file(self):
		self.assertTrue(site_history.ensure(self.site))
		self.assertFalse(site_history.ensure(self.site))
		self.assertEqual(site_history.changes(self.site), [])
		# Changed the way Umbraco, SFTP or AI would: on disk, nobody tells Harbor
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Changed</h1>\n")
		(self.site / "new.js").write_text("let a = 1;\n")
		(self.site / "appsettings.json").unlink()
		(self.site / "umbraco" / "Logs" / "log2.json").write_text("y")
		(self.site / "bin" / "other.dll").write_bytes(b"\0")
		os.utime(self.site / "Views" / "Home.cshtml", (1765400000, 1765400000))
		changed = int(os.stat(self.site / "new.js").st_mtime)
		# When each was changed, as the disk says: none for the one deleted. The newest change first, a deleted file last
		self.assertEqual(site_history.changes(self.site), [
			{"path": "new.js", "state": "added", "changed": changed}, {"path": "Views/Home.cshtml", "state": "modified", "changed": 1765400000},
			{"path": "appsettings.json", "state": "deleted", "changed": None}])
		# The site has no .git of its own
		self.assertFalse((self.site / ".git").exists())
		said = site_history.compare(self.site, "Views/Home.cshtml")
		self.assertEqual((said["before"], said["after"]), ("<h1>Hello</h1>\n", "<h1>Changed</h1>\n"))
		os.chmod(self.site / "Views" / "Home.cshtml", 0o640)
		self.assertEqual(site_history.rollback(self.site, "Views/Home.cshtml"), "restored")
		self.assertEqual((self.site / "Views" / "Home.cshtml").read_text(), "<h1>Hello</h1>\n")
		self.assertEqual(os.stat(self.site / "Views" / "Home.cshtml").st_mode & 0o777, 0o640)
		self.assertEqual(site_history.rollback(self.site, "appsettings.json"), "made")
		self.assertEqual((self.site / "appsettings.json").read_text(), '{"a": 1}\n')
		self.assertEqual(site_history.rollback(self.site, "new.js"), "removed")
		self.assertFalse((self.site / "new.js").exists())
		self.assertEqual(site_history.changes(self.site), [])
		# What it was before each rollback is a snapshot of its own, a version to go back to; the list is still since the start
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["rollback", "rollback", "rollback", "start"])
		kept = site_history.git(self.site, "show", "HEAD~2:Views/Home.cshtml").stdout
		self.assertEqual(kept, "<h1>Changed</h1>\n")

	def test_a_change_made_in_umbraco_in_the_main_sites_publish_folder_is_seen(self):
		"""A view changed in Umbraco's backoffice on dev.vns.dk was not in Changes: Umbraco runs from the main site's
		_publish, which was left out, and its own folders were left out only at the top"""
		publish = self.site / "_publish"
		(publish / "Views").mkdir(parents=True)
		(publish / "Views" / "Angular.cshtml").write_text("<div></div>\n")
		for folder in ("umbraco/Data/TEMP", "umbraco/Logs", "wwwroot/media/1", "wwwroot/scripts", "refs"):
			(publish / folder).mkdir(parents=True)
		(publish / "wwwroot" / "scripts" / "site.js").write_text("let a;\n")
		site_history.ensure(self.site)
		(publish / "Views" / "Angular.cshtml").write_text("<div>Changed in Umbraco</div>\n")
		(publish / "umbraco" / "Data" / "Umbraco.sqlite.db-wal").write_bytes(b"\0")
		(publish / "umbraco" / "Data" / "TEMP" / "state.invalid").write_text("x")
		(publish / "umbraco" / "Logs" / "log.json").write_text("x")
		(publish / "wwwroot" / "media" / "1" / "a.jpg").write_bytes(b"\0")
		(publish / "refs" / "a.dll").write_bytes(b"\0")
		(publish / "libicuuc.so.72.1.0.3").write_bytes(b"\0")
		(publish / "wwwroot" / "scripts" / "site.js").write_text("let b;\n")
		(publish / "uSync" / "Root" / "Templates").mkdir(parents=True)
		(publish / "uSync" / "Root" / "Templates" / "78eb786a.config").write_text("<Template />\n")
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)),
			["_publish/Views/Angular.cshtml", "_publish/wwwroot/scripts/site.js"])

	def test_a_history_whose_exclude_list_changed_goes_on_with_what_it_takes_in_now(self):
		"""After an update that keeps more (the main site's _publish) or less (uSync): nothing of it is listed as changed,
		and what is left out now goes from the earlier snapshots (it took 16.7 MB with nothing changed)"""
		(self.site / "uSync").mkdir()
		(self.site / "uSync" / "a.config").write_text("one\n")
		site_history.ensure(self.site)
		exclude = os.path.join(site_history.git_dir(self.site), "info", "exclude")
		with open(exclude, "w", encoding="utf-8") as out:
			out.write("# older\n_publish/\n")
		(self.site / "_publish").mkdir()
		(self.site / "_publish" / "page.cshtml").write_text("x\n")
		site_history.snapshot(self.site, "auto")
		self.assertFalse(site_history.ensure(self.site))
		self.assertEqual(site_history.changes(self.site), [])
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["start"])
		self.assertEqual(site_history.versions(self.site, "_publish/page.cshtml")[0]["reason"], "start")
		(self.site / "uSync" / "a.config").write_text("two\n")
		self.assertEqual(site_history.changes(self.site), [])
		self.assertNotIn("uSync/a.config", site_history.git(self.site, "ls-tree", "-r", "--name-only", "HEAD").stdout)
		# An environment's folder skipped (one added): written, the history goes on
		self.assertFalse(site_history.ensure(self.site, ["_production"]))
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["start"])

	def plain_site(self):
		"""An HTML or Python site: no project, no Umbraco"""
		for folder in ("umbraco", "bin"):
			shutil.rmtree(self.site / folder)
		return self.site

	def write(self, names, text):
		for name in names:
			(self.site / name).parent.mkdir(parents=True, exist_ok=True)
			(self.site / name).write_text(text)

	def test_every_file_that_can_be_edited_is_followed_wherever_it_lies(self):
		"""scripts/ in a site's root was left out (Harbor's own lay there), and folders only a C# site builds were left out
		of HTML and Python sites too"""
		self.plain_site()
		followed = ["index.html", "css/site.css", "style/a.css", "scripts/menu.js", "scripts/import.py", "js/app.js", "pages/scripts/b.js",
			"bin/run.py", "media/player.js", "refs/notes.txt", "app/templates/base.html", "requirements.txt", "data/list.json", "img/logo.svg"]
		left = ["scripts/publish.sh", "scripts/data_sync.json", "scripts/targets/production/publish_prod.sh", "bin/tool.exe", "bin/a.dll", "img/a.png",
			"venv/lib/x.py", "node_modules/a/index.js", "app/__pycache__/a.txt", "logs/a.txt", "db.sqlite3", "app.db-wal", "lib/mod.pyd"]
		self.write(followed + left, "one\n")
		site_history.ensure(self.site)
		self.write(followed + left, "two\n")
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)), sorted(followed))
		self.assertNotIn("C# and Umbraco", [kind["title"] for kind in site_history.system_excludes(str(self.site))])

	def test_an_umbraco_sites_own_scripts_are_followed_its_system_folders_not(self):
		names = ["scripts/pack.sh", "wwwroot/css/site.css", "wwwroot/scripts/a.js"]
		left = ["bin/a.json", "obj/a.json", "umbraco/Data/a.json", "umbraco/Logs/a.json", "uSync/v17/a.config", "wwwroot/media/1/a.txt", "App_Data/a.txt"]
		self.write(names + left, "one\n")
		site_history.ensure(self.site)
		self.write(names + left, "two\n")
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)), sorted(names))

	def test_a_history_from_before_goes_on_and_takes_in_what_was_left_out(self):
		"""An older Harbor's history, with changes made on the site: its versions stay, and what it follows from now on is
		not listed until it is changed"""
		self.plain_site()
		self.write(["scripts/menu.js", "bin/run.py"], "one\n")
		site_history.ensure(self.site)
		with open(os.path.join(site_history.git_dir(self.site), "info", "exclude"), "w", encoding="utf-8") as out:
			out.write("# older\n/scripts/\nbin/\n")
		site_history.clear_files(self.site, ["index.html"])
		site_history.git(self.site, "rm", "-r", "-q", "--cached", "scripts", "bin")
		site_history.git(self.site, "commit", "-q", "--amend", "-m", "start")
		home = self.site / "Views" / "Home.cshtml"
		home.write_text("<h1>Edited</h1>\n")
		site_history.snapshot(self.site, "auto")
		# Not yet taken as a snapshot: still listed after it
		(self.site / "appsettings.json").write_text('{"a": 2}\n')
		site_history.ensure(self.site)
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)), ["Views/Home.cshtml", "appsettings.json"])
		self.assertEqual([item["reason"] for item in site_history.versions(self.site, "Views/Home.cshtml")], ["auto", "start"])
		(self.site / "scripts" / "menu.js").write_text("two\n")
		self.assertIn("scripts/menu.js", [item["path"] for item in site_history.changes(self.site)])
		self.assertEqual(site_history.compare(self.site, "scripts/menu.js")["before"], "one\n")

	def test_a_history_cleared_holds_its_start_alone(self):
		"""Clear history… left 38 KB and its button: the start taken again is the files as they are, not a history yet"""
		self.assertEqual(site_history.count(self.site), 0)
		site_history.ensure(self.site)
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Changed</h1>\n")
		site_history.snapshot(self.site, "auto")
		self.assertEqual(site_history.count(self.site), 2)
		site_history.remove(self.site)
		site_history.ensure(self.site)
		self.assertEqual(site_history.count(self.site), 1)

	def test_the_whole_site_turned_on_turns_each_environment_on(self):
		"""Each environment turned off one by one, then the site On: every one stayed off"""
		old = site_history.SETTINGS
		site_history.SETTINGS = os.path.join(self.tmp.name, "history.json")
		self.addCleanup(setattr, site_history, "SETTINGS", old)
		for env in ("main", "test"):
			site_history.track("shop.example.com", False, env)
		site_history.track("shop.example.com", False)
		site_history.track("shop.example.com", True)
		self.assertTrue(site_history.tracked("shop.example.com", "main"))
		self.assertTrue(site_history.tracked("shop.example.com", "test"))
		self.assertEqual(site_history.settings()["off_sites"], [])

	def test_a_history_with_its_start_alone_takes_nothing_in_the_total(self):
		"""Every site off and its history deleted, Settings said 2.0 MB for 15 folders: their starts"""
		site_history.ensure(self.site)
		self.assertEqual(site_history.size(), (0, 0))
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Changed</h1>\n")
		site_history.snapshot(self.site, "auto")
		used, count = site_history.size()
		self.assertEqual(count, 1)
		self.assertGreater(used, 0)

	def test_turned_on_again_with_nothing_changed_is_no_history(self):
		"""Off and on again: a second start with nothing changed made it look as if it had a history (39 KB, Clear history…)"""
		site_history.ensure(self.site)
		site_history.snapshot(self.site, "start", force=True)
		self.assertEqual(site_history.count(self.site), 1)
		# After a change, a start is still taken: the changes are listed from it
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Changed</h1>\n")
		site_history.snapshot(self.site, "auto")
		site_history.snapshot(self.site, "publish-after", force=True)
		self.assertEqual(site_history.count(self.site), 3)

	def test_a_site_turned_off_is_not_tracked_and_turned_on_again_is(self):
		"""Settings, Changes: an administrator turns a site's history off and on; the others stay as they are"""
		site_history.SETTINGS = os.path.join(self.tmp.name, "history.json")
		self.addCleanup(setattr, site_history, "SETTINGS", "/var/lib/harbor/history.json")
		self.assertTrue(site_history.tracked("shop.example.com"))
		site_history.track("shop.example.com", False)
		self.assertFalse(site_history.tracked("shop.example.com"))
		self.assertTrue(site_history.tracked("other.example.com"))
		self.assertEqual(site_history.settings()["keep_months"], site_history.KEEP_DEFAULT)
		site_history.track("shop.example.com", True)
		self.assertTrue(site_history.tracked("shop.example.com"))
		self.assertEqual(site_history.settings()["off_sites"], [])
		# One environment alone: the site and its other folders go on
		site_history.track("shop.example.com", False, "staging")
		self.assertFalse(site_history.tracked("shop.example.com", "staging"))
		self.assertTrue(site_history.tracked("shop.example.com", "production"))
		self.assertTrue(site_history.tracked("shop.example.com", "main"))
		self.assertTrue(site_history.tracked("shop.example.com"))
		# The whole site off holds every folder, and turned on again every one of them is on
		site_history.track("shop.example.com", False)
		self.assertFalse(site_history.tracked("shop.example.com", "production"))
		site_history.track("shop.example.com", True)
		self.assertTrue(site_history.tracked("shop.example.com", "staging"))

	def test_secrets_bytecode_and_virtual_environments_are_left_out(self):
		"""susanne.schlager.dk's Changes listed data/secret.key and __pycache__/app.cpython-314.pyc"""
		for path in ("data/secret.key", "__pycache__/app.cpython-314.pyc", "venv/bin/python", ".env", "app/app.py"):
			(self.site / path).parent.mkdir(parents=True, exist_ok=True)
			(self.site / path).write_text("x\n")
		site_history.ensure(self.site)
		for path in ("data/secret.key", "__pycache__/app.cpython-314.pyc", "venv/bin/python", ".env"):
			(self.site / path).write_text("y\n")
		(self.site / "app" / "app.py").write_text("y\n")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["app/app.py"])

	def test_each_change_is_a_version_of_its_own_and_the_list_starts_at_the_start(self):
		"""Snapshots every few minutes make each change a version of the file; the list of changes stays since the start
		(not the newest snapshot), and a file goes back to any version, not only to the start"""
		site_history.ensure(self.site)
		start = site_history.head(self.site)
		page = self.site / "Views" / "Home.cshtml"
		page.write_text("<h1>One</h1>\n")
		self.assertEqual(site_history.watch([str(self.site)]), [str(self.site)])
		page.write_text("<h1>Two</h1>\n<p>more</p>\n")
		self.assertEqual(site_history.watch([str(self.site)]), [str(self.site)])
		self.assertEqual(site_history.watch([str(self.site)]), [])
		page.write_text("<h1>Three</h1>\n")
		self.assertEqual(site_history.start(self.site), start)
		self.assertEqual([(item["path"], item["state"]) for item in site_history.changes(self.site)], [("Views/Home.cshtml", "modified")])
		versions = site_history.versions(self.site, "Views/Home.cshtml")
		self.assertEqual([item["said"] for item in versions], ["Now", "Changed", "Changed", "History started"])
		self.assertEqual((versions[1]["added"], versions[1]["removed"]), (2, 1))
		self.assertEqual(versions[3]["state"], "added")
		# Back to the version before the newest snapshot: not the start
		self.assertEqual(site_history.rollback(self.site, "Views/Home.cshtml", versions[2]["id"]), "restored")
		self.assertEqual(page.read_text(), "<h1>One</h1>\n")
		# Three was kept first, as a version to go back to
		self.assertEqual(site_history.versions(self.site, "Views/Home.cshtml")[1]["said"], "Before a rollback")
		# Accept is the new start, also with nothing changed since the last snapshot
		site_history.watch([str(self.site)])
		self.assertTrue(site_history.snapshot(self.site, "accept", force=True))
		self.assertEqual(site_history.changes(self.site), [])
		self.assertNotEqual(site_history.start(self.site), start)
		with self.assertRaises(ValueError):
			site_history.versions(self.site, "../outside.txt")

	def test_a_file_accepted_on_its_own_leaves_the_list_and_the_others_stay(self):
		"""Accept in a file's diff accepts that file alone: the others, not looked at yet, stay listed. Changed again it
		is listed again; a whole Accept (a new start) forgets it (1.0.294)"""
		site_history.ensure(self.site)
		home = self.site / "Views" / "Home.cshtml"
		home.write_text("<h1>Changed</h1>\n")
		(self.site / "appsettings.json").write_text('{"a": 2}\n')
		site_history.accept(self.site, "Views/Home.cshtml")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		# Its change kept in the history: its versions have it
		self.assertEqual(site_history.versions(self.site, "Views/Home.cshtml")[0]["reason"], "accept-file")
		home.write_text("<h1>Again</h1>\n")
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)), ["Views/Home.cshtml", "appsettings.json"])
		site_history.accept(self.site, "Views/Home.cshtml")
		# Changed back to what the start had: a change from what was accepted, so it is listed (1.0.294)
		home.write_text("<h1>Hello</h1>\n")
		# The newest change first
		self.assertEqual(site_history.changes(self.site)[0], {"path": "Views/Home.cshtml", "state": "modified", "changed": int(home.stat().st_mtime)})
		site_history.accept(self.site, "Views/Home.cshtml")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		# Accepted deleted, then made again: new since it was accepted
		(self.site / "appsettings.json").unlink()
		site_history.accept(self.site, "appsettings.json")
		self.assertEqual(site_history.changes(self.site), [])
		(self.site / "appsettings.json").write_text('{"a": 1}\n')
		self.assertEqual([(item["path"], item["state"]) for item in site_history.changes(self.site)], [("appsettings.json", "added")])
		site_history.accept(self.site)
		self.assertEqual(site_history.changes(self.site), [])
		self.assertEqual(site_history.accepted(self.site), {})
		# Accepted deleted: gone from the list while it stays gone
		(self.site / "appsettings.json").unlink()
		site_history.accept(self.site, "appsettings.json")
		self.assertEqual(site_history.changes(self.site), [])
		with self.assertRaises(ValueError):
			site_history.accept(self.site, "../outside.txt")

	def test_what_a_sync_sent_is_accepted_and_the_rest_stays(self):
		"""A sync is a choice of what the sites hold: the files it sent leave Changes on the sites it went from and to,
		those it did not send stay listed"""
		site_history.ensure(self.site)
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Synced</h1>\n")
		(self.site / "appsettings.json").write_text('{"a": 2}\n')
		self.assertEqual(site_history.accept_synced(str(self.site), ["Views", "wwwroot/css", "uSync/v17/usync.config"]), ["Views/Home.cshtml"])
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		self.assertEqual(site_history.snapshots(self.site)[0]["reason"], "sync")
		# Nothing sent was changed: nothing accepted, no snapshot
		self.assertEqual(site_history.accept_synced(str(self.site), ["Views"]), [])

	def test_a_sync_from_a_build_accepts_in_its_projects_history(self):
		"""A main site runs from _publish in its project folder, whose history holds its files as _publish/…"""
		publish = self.site / "_publish" / "Views"
		publish.mkdir(parents=True)
		(publish / "ROOT.cshtml").write_text("a\n")
		site_history.ensure(self.site)
		(publish / "ROOT.cshtml").write_text("b\n")
		self.assertEqual(site_history.accept_synced(str(self.site / "_publish"), ["Views"]), ["_publish/Views/ROOT.cshtml"])
		self.assertEqual(site_history.changes(self.site), [])

	def test_no_history_no_accept(self):
		self.assertEqual(site_history.accept_synced(str(self.site), ["Views"]), [])

	def test_a_file_rolled_back_to_an_older_version_is_accepted(self):
		"""Rolled back to a version before the start, the file holds what was chosen: it leaves the list, the others
		stay, and what it was is a version to go back to (1.0.294)"""
		site_history.ensure(self.site)
		home = self.site / "Views" / "Home.cshtml"
		home.write_text("<h1>One</h1>\n")
		older = site_history.snapshot(self.site, "auto")
		home.write_text("<h1>Two</h1>\n")
		site_history.accept(self.site)
		home.write_text("<h1>Three</h1>\n")
		(self.site / "appsettings.json").write_text('{"a": 2}\n')
		self.assertEqual(site_history.rollback(self.site, "Views/Home.cshtml", older), "restored")
		self.assertEqual(home.read_text(), "<h1>One</h1>\n")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["appsettings.json"])
		self.assertIn("rollback", [version["reason"] for version in site_history.versions(self.site, "Views/Home.cshtml")])

	def test_snapshots_older_than_the_months_kept_go_and_the_one_at_the_limit_is_the_first(self):
		"""Settings' cleanup: the snapshots before the limit go, the one at the limit stays as the history's first (the
		folder as it was then), nothing after it changes, the files only they held are packed away, and the history goes
		on as before"""
		import time
		site_history.SETTINGS = os.path.join(self.tmp.name, "history.json")
		self.addCleanup(setattr, site_history, "SETTINGS", "/var/lib/harbor/history.json")
		page = self.site / "Views" / "Home.cshtml"
		site_history.ensure(self.site)
		for text in ("one", "two", "three"):
			time.sleep(1.1)
			page.write_text(f"<h1>{text}</h1>\n")
			site_history.snapshot(self.site, "auto")
		listed = site_history.snapshots(self.site)
		self.assertEqual(len(listed), 4)
		# The limit between "two" and "three": start and "one" go, "two" is the first
		limit = (listed[1]["at"] + listed[0]["at"]) / 2
		self.assertEqual(site_history.prune(self.site, 1, now=limit + site_history.MONTH), 2)
		self.assertEqual([item["id"] for item in site_history.snapshots(self.site)], [listed[0]["id"], listed[1]["id"]])
		self.assertEqual(site_history.start(self.site), listed[1]["id"])
		self.assertEqual([item["said"] for item in site_history.versions(self.site, "Views/Home.cshtml")], ["Changed", "Changed"])
		self.assertEqual(site_history.git(self.site, "cat-file", "-e", listed[3]["id"], check=False).returncode != 0, True)
		# Nothing more to go; and the history goes on
		self.assertEqual(site_history.prune(self.site, 1, now=limit + site_history.MONTH), 0)
		page.write_text("<h1>four</h1>\n")
		self.assertTrue(site_history.snapshot(self.site, "auto"))
		self.assertEqual(site_history.rollback(self.site, "Views/Home.cshtml", listed[1]["id"]), "restored")
		self.assertEqual(page.read_text(), "<h1>two</h1>\n")
		# Kept all: nothing goes; the choices are Settings' alone
		self.assertEqual(site_history.prune(self.site, 0), 0)
		self.assertEqual(site_history.settings()["keep_months"], 12)
		self.assertEqual(site_history.save_settings(keep_months=3)["keep_months"], 3)
		with self.assertRaises(ValueError):
			site_history.save_settings(keep_months=2)
		done = site_history.cleanup()
		self.assertEqual((done["snapshots"], done["histories"]), (0, 1))
		self.assertEqual(site_history.settings()["last_cleanup"]["histories"], 1)

	def test_a_snapshot_is_the_new_start_and_older_ones_can_be_compared_with(self):
		site_history.ensure(self.site)
		first = site_history.head(self.site)
		(self.site / "a.txt").write_text("1\n")
		self.assertTrue(site_history.snapshot(self.site, "accept"))
		self.assertEqual(site_history.snapshot(self.site, "nightly"), "")
		self.assertEqual(site_history.changes(self.site), [])
		self.assertEqual([(item["path"], item["state"]) for item in site_history.changes(self.site, first)], [("a.txt", "added")])
		self.assertEqual(site_history.snapshots(self.site)[0]["said"], "Accepted")
		self.assertEqual(site_history.changes(self.site, "not-a-snapshot"), [])

	def test_large_files_and_paths_out_of_the_folder_are_not_taken(self):
		site_history.ensure(self.site)
		(self.site / "big.bin").write_bytes(b"x" * (site_history.MAX_FILE + 1))
		self.assertEqual(site_history.changes(self.site), [])
		site_history.snapshot(self.site, "accept")
		self.assertNotIn("big.bin", site_history.git(self.site, "ls-files").stdout)
		with self.assertRaises(ValueError):
			site_history.rollback(self.site, "../other/file")
		with self.assertRaises(ValueError):
			site_history.compare(self.site, "../../etc/passwd")


	def test_an_environment_in_the_main_folder_is_left_to_its_own_history(self):
		(self.site / "_production" / "Views").mkdir(parents=True)
		(self.site / "_production" / "Views" / "Home.cshtml").write_text("published\n")
		site_history.ensure(self.site, ["_production"])
		site_history.ensure(self.site / "_production")
		self.assertNotIn("_production", site_history.git(self.site, "ls-files").stdout)
		(self.site / "_production" / "Views" / "Home.cshtml").write_text("changed\n")
		self.assertEqual(site_history.changes(self.site), [])
		self.assertEqual([(item["path"], item["state"]) for item in site_history.changes(self.site / "_production")], [("Views/Home.cshtml", "modified")])

	def test_the_history_of_a_folder_that_is_gone_is_removed(self):
		site_history.ensure(self.site)
		gitdir = site_history.git_dir(self.site)
		self.assertTrue(os.path.isdir(gitdir))
		self.assertEqual(site_history.forget_missing(), [])
		shutil.rmtree(self.site)
		self.assertEqual(site_history.forget_missing(), [os.path.realpath(self.site)])
		self.assertFalse(os.path.isdir(gitdir))

	def test_the_versions_always_start_with_now(self):
		"""A file unchanged since its newest version had no Now: that version stood greyed at the top. It is Now, with when
		and why it was made under it, and the one before it is the first to go back to"""
		js = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text()
		body = js[js.index("async function changesCompare("):js.index("async function changesRollback(")]
		self.assertIn('const now = changedNow || (older[0] ? { ...older[0], id: "", same: true } : null);', body)
		self.assertIn("const choices = changedNow ? older : older.slice(1);", body)
		self.assertIn("...choices.map((version) =>", body)
		self.assertNotIn("disabled: !choosable", body)
		# Opened on Now, its own change (an older one was chosen first)
		self.assertIn("let chosen = now || choices[0] || null;", body)

	def test_now_says_its_lines_as_each_version_does(self):
		"""A file changed since its newest snapshot showed Now with no +/−, as if nothing were counted: its lines added and
		removed since that snapshot, and a new file's all added"""
		site_history.ensure(self.site)
		page = self.site / "Views" / "Home.cshtml"
		page.write_text("<h1>Hello</h1>\n<br>\n<p>More</p>\n")
		now = site_history.versions(self.site, "Views/Home.cshtml")[0]
		self.assertEqual((now["said"], now["added"], now["removed"]), ("Now", 2, 0))
		(self.site / "Views" / "New.cshtml").write_text("a\nb\nc\n")
		now = site_history.versions(self.site, "Views/New.cshtml")[0]
		self.assertEqual((now["state"], now["added"], now["removed"]), ("added", 3, 0))
		(self.site / "bin" / "shop.dll").unlink()
		(self.site / "Views" / "Pic.dat").write_bytes(b"\0\1\2")
		self.assertEqual(site_history.versions(self.site, "Views/Pic.dat")[0]["added"], None)

	def test_lines_are_counted_as_the_diff_shows_them(self):
		"""Two lines deleted from the end of a file with Windows line endings said −3 +1 beside two red lines: the line
		left last lost its CRLF, which the diff does not show. A change of line endings alone says so, with no count"""
		page = self.site / "Views" / "Home.cshtml"
		page.write_bytes(b"@{\r\n}\r\nWelcome\r\n<br>\r\nGreat!")
		site_history.ensure(self.site)
		page.write_bytes(b"@{\r\n}\r\nWelcome")
		now = site_history.versions(self.site, "Views/Home.cshtml")[0]
		self.assertEqual((now["added"], now["removed"], now["endings"]), (0, 2, False))
		site_history.snapshot(self.site, "auto")
		page.write_bytes(b"@{\n}\nWelcome")
		now = site_history.versions(self.site, "Views/Home.cshtml")[0]
		self.assertEqual((now["said"], now["added"], now["endings"]), ("Now", None, True))
		site_history.snapshot(self.site, "auto")
		listed = site_history.versions(self.site, "Views/Home.cshtml")
		self.assertEqual([(item["added"], item["removed"], item["endings"]) for item in listed[:2]], [(None, None, True), (0, 2, False)])

	def test_a_publish_does_not_empty_the_list(self):
		"""A publish emptied Changes, as if what was changed on the site were gone: it is a version, the list goes on from
		the start or the last Accept. What the publish itself changed is not listed, nor the packages' own files"""
		site_history.ensure(self.site)
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Edited on the site</h1>\n")
		site_history.publishing(self.site, True)
		self.assertTrue(site_history.is_publishing(self.site))
		# Written by the publish, and seen by the watch while it runs
		(self.site / "Site.json").write_text('{"built": 1}\n')
		self.assertEqual(site_history.watch([self.site]), [self.site])
		(self.site / "Site.json").write_text('{"built": 2}\n')
		(self.site / "poda.example").write_bytes(b"\x7fELF\x02program")
		plugin = self.site / "wwwroot" / "App_Plugins" / "Some.Package"
		plugin.mkdir(parents=True)
		(plugin / "package.js").write_text("x\n")
		site_history.publishing(self.site, False)
		self.assertFalse(site_history.is_publishing(self.site))
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["Views/Home.cshtml"])
		said = [snapshot["said"] for snapshot in site_history.snapshots(self.site)[:3]]
		self.assertEqual(said, ["After a publish", "During a publish", "Before a publish"])
		# Changed on the site after the publish: listed again
		(self.site / "Site.json").write_text('{"built": 2, "edited": true}\n')
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)), ["Site.json", "Views/Home.cshtml"])
		site_history.accept(self.site)
		self.assertEqual(site_history.changes(self.site), [])

	def publish(self, version, home=None):
		site_history.publishing(self.site, True)
		(self.site / "appsettings-schema.json").write_text(f'{{"v": {version}}}\n')
		plugin = self.site / "_publish" / "wwwroot" / "App_Plugins" / "Some.Package"
		plugin.mkdir(parents=True, exist_ok=True)
		(plugin / "package.js").write_text(f"let version = {version};\n")
		site_history.watch([self.site])
		if home:
			(self.site / "Views" / "Home.cshtml").write_text(home)
		site_history.publishing(self.site, False)

	def test_a_publish_alone_makes_no_history(self):
		"""The bug: a history just cleared was back after the next publish, with nothing changed on the site"""
		site_history.ensure(self.site)
		old = site_history.git(self.site, "rev-parse", "HEAD:Views/Home.cshtml").stdout.strip()
		self.publish(1)
		self.publish(2, "<h1>Published</h1>\n")
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["start"])
		self.assertEqual((site_history.changes(self.site), site_history.kept_files(self.site)), ([], []))
		# From the files as they are now, the old ones gone from the disk too, and a file still said to be a publish's
		self.assertEqual(site_history.git(self.site, "show", "HEAD:Views/Home.cshtml").stdout, "<h1>Published</h1>\n")
		self.assertNotEqual(site_history.git(self.site, "cat-file", "-e", old, check=False).returncode, 0)
		found = site_history.last_changes(str(self.site), ["Views/Home.cshtml", "appsettings.json"])
		self.assertEqual({path: item["what"] for path, item in found.items()}, {"Views/Home.cshtml": "publish"})
		# What a package writes after the publish is not the site's either
		(self.site / "_publish" / "wwwroot" / "App_Plugins" / "Some.Package" / "late.js").write_text("x\n")
		site_history.watch([self.site])
		self.assertEqual(site_history.count(self.site), 1)

	def test_a_publish_keeps_the_history_of_what_was_changed_on_the_site(self):
		site_history.ensure(self.site)
		home = self.site / "Views" / "Home.cshtml"
		home.write_text("<h1>Edited on the site</h1>\n")
		self.publish(1, "<h1>Published over it</h1>\n")
		said = [item["reason"] for item in site_history.snapshots(self.site)]
		self.assertEqual(said, ["publish-after", "publish", "publish-before", "start"])
		site_history.nightly({str(self.site): ()})
		self.assertEqual(len(site_history.versions(self.site, "Views/Home.cshtml")), 3)
		# Accepted is kept too: its earlier versions are still there to go back to
		site_history.accept(self.site)
		self.publish(2)
		self.assertIn("Views/Home.cshtml", [item["path"] for item in site_history.kept_files(self.site)])

	def test_no_history_comes_to_be_before_a_file_was_in_changes(self):
		"""Nor while a publish runs, by an AI message, by Accept with nothing to accept, or by Exclude… and back"""
		site_history.ensure(self.site)
		home, plugin = self.site / "Views" / "Home.cshtml", self.site / "App_Plugins" / "Some.Package"
		plugin.mkdir(parents=True)
		site_history.publishing(self.site, True)
		home.write_text("<h1>Published</h1>\n")
		site_history.watch([self.site])
		self.assertEqual(site_history.count(self.site), 1)
		site_history.publishing(self.site, False)
		for reason in ("ai", "auto", "nightly", "publish-before"):
			(plugin / "package.js").write_text(reason)
			site_history.snapshot(self.site, reason)
			self.assertEqual(site_history.count(self.site), 1, reason)
		site_history.accept(self.site)
		self.assertEqual(site_history.count(self.site), 1)
		self.leave_out("Views/Home.cshtml")
		self.assertEqual(site_history.count(self.site), 1)
		site_history.publishing(self.site, True)
		(self.site / "Site.json").write_text("built\n")
		site_history.publishing(self.site, False)
		self.leave_out()
		self.assertEqual((site_history.count(self.site), site_history.changes(self.site), site_history.kept_files(self.site)), (1, [], []))
		# The first file in Changes is what makes one, with the version before it to go back to
		home.write_text("<h1>Edited on the site</h1>\n")
		self.assertEqual([item["path"] for item in site_history.changes(self.site)], ["Views/Home.cshtml"])
		site_history.watch([self.site])
		self.assertEqual([item["reason"] for item in site_history.versions(self.site, "Views/Home.cshtml")], ["auto", "start"])

	def test_a_projects_own_files_are_changes_whoever_changed_them(self):
		"""The project file changed by a package update, or a file AI wrote while a publish ran, was said to be the
		publish's: not in Changes, so with the history only of what is there, its versions would be lost"""
		project, home, built = self.site / "shop.csproj", self.site / "Views" / "Home.cshtml", self.site / "_publish" / "Views"
		project.write_text("<Package Version=\"1\" />\n")
		built.mkdir(parents=True)
		(built / "Home.cshtml").write_text("<h1>Hello</h1>\n")
		site_history.ensure(self.site)
		site_history.snapshot(self.site, "ai")
		site_history.publishing(self.site, True)
		project.write_text("<Package Version=\"2\" />\n")
		home.write_text("<h1>By AI</h1>\n")
		self.assertEqual(sorted(item["path"] for item in site_history.changes(self.site)), ["Views/Home.cshtml", "shop.csproj"])
		site_history.watch([self.site])
		(built / "Home.cshtml").write_text("<h1>By AI</h1>\n")
		(self.site / "appsettings-schema.json").write_text("{}\n")
		site_history.publishing(self.site, False)
		for listed in (site_history.changes(self.site), site_history.kept_files(self.site)):
			self.assertEqual(sorted(item["path"] for item in listed), ["Views/Home.cshtml", "shop.csproj"])
		self.assertEqual(len(site_history.versions(self.site, "shop.csproj")), 2)
		self.assertEqual(site_history.last_changes(str(self.site), ["shop.csproj"])["shop.csproj"]["what"], "changed")

	def test_a_publish_is_said_once_by_whoever_starts_it(self):
		"""By the admin that runs it and by the publish itself: the inner one leaves the outer's mark, and none where it is off"""
		self.assertEqual(site_history.publish_starts(str(self.site)), "")
		site_history.ensure(self.site)
		folder = site_history.publish_starts(str(self.site))
		self.assertTrue(site_history.is_publishing(self.site))
		self.assertEqual(site_history.publish_starts(str(self.site)), "")
		site_history.publishing(folder, False)
		self.assertFalse(site_history.is_publishing(self.site))
		site_history.track("shop.example.com", False)
		self.assertEqual(site_history.publish_starts(str(self.site)), "")

	def test_a_history_of_publishes_from_before_is_cleaned_up_at_night(self):
		site_history.ensure(self.site)
		for version in (1, 2):
			(self.site / "Site.json").write_text(f"{version}\n")
			site_history.git(self.site, "add", "-A")
			site_history.git(self.site, "commit", "-q", "-m", "publish-after")
		self.assertEqual(site_history.count(self.site), 3)
		site_history.nightly({str(self.site): ()})
		self.assertEqual(site_history.count(self.site), 1)

	def test_the_newest_change_is_listed_first(self):
		"""ROOT.cshtml changed last stood under ErrorPage.cshtml, the list was by name: by when each was changed, to the
		part of a second"""
		site_history.ensure(self.site)
		root, error = self.site / "Views" / "ROOT.cshtml", self.site / "Views" / "ErrorPage.cshtml"
		error.write_text("error\n")
		root.write_text("root\n")
		os.utime(error, (1765400000.2, 1765400000.2))
		os.utime(root, (1765400000.7, 1765400000.7))
		self.assertEqual([item["path"] for item in site_history.changes(self.site)][:2], ["Views/ROOT.cshtml", "Views/ErrorPage.cshtml"])

	def test_a_version_is_shown_with_its_own_change(self):
		"""Now and the version under it showed the same diff (each beside the file as it is now): a version beside the
		one before it, until= the version"""
		site_history.ensure(self.site)
		first = site_history.head(self.site)
		page = self.site / "Views" / "Home.cshtml"
		page.write_text("<h1>Two</h1>\n")
		site_history.watch([str(self.site)])
		second = site_history.head(self.site)
		page.write_text("<h1>Three</h1>\n")
		own = site_history.compare(self.site, "Views/Home.cshtml", first, second)
		self.assertEqual((own["before"], own["after"]), ("<h1>Hello</h1>\n", "<h1>Two</h1>\n"))
		self.assertEqual(site_history.compare(self.site, "Views/Home.cshtml", second)["after"], "<h1>Three</h1>\n")
		with self.assertRaises(ValueError):
			site_history.compare(self.site, "Views/Home.cshtml", first, "nothere")

	def test_a_file_saved_in_umbraco_is_a_version_by_whom(self):
		"""Three saves in Umbraco within ten minutes were one version, and it said Changed: each save told by the package
		is a snapshot of its own, said as Saved in Umbraco by its user"""
		site_history.ensure(self.site)
		page = self.site / "Views" / "Home.cshtml"
		for text in ("<h1>One</h1>\n", "<h1>Two</h1>\n", "<h1>Three</h1>\n"):
			page.write_text(text)
			self.assertTrue(site_history.snapshot(self.site, site_history.umbraco_reason("Jane Doe")))
		versions = site_history.versions(self.site, "Views/Home.cshtml")
		self.assertEqual([item["said"] for item in versions], ["Saved in Umbraco by Jane Doe"] * 3 + ["History started"])
		self.assertEqual(versions[0]["reason"], "umbraco")
		# One line, said as it is, however it was sent; nobody named: Saved in Umbraco
		self.assertEqual(site_history.umbraco_reason("Jane\nDoe\x07"), "umbraco:JaneDoe")
		self.assertEqual(site_history.umbraco_reason(""), "umbraco")
		self.assertEqual(site_history.reason_of("umbraco"), ("umbraco", "Saved in Umbraco"))
		self.assertEqual(site_history.reason_of("auto"), ("auto", "Changed"))

	def test_one_action_for_the_version_chosen(self):
		"""Accept file with Now chosen (while it is listed), Roll back… with an older one, in the same place at the foot:
		never Accept while an older version is looked at"""
		js = (Path(__file__).resolve().parents[2] / "admin/static/app.js").read_text()
		body = js[js.index("async function changesCompare("):js.index("async function changesRollback(")]
		self.assertIn("const action = chosen?.id ? (changesMayRollBack(view) ? rollback : null) : listedNow ? acceptFile : null;", body)
		self.assertIn('tonedButton("Roll back…", "undo", "purple"', body)
		self.assertNotIn("rollback.style.visibility", body)

if __name__ == "__main__":
	unittest.main()
