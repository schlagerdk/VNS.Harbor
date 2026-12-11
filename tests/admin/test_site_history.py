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
		self.site = Path(self.tmp.name, "www", "shop.example.com")
		(self.site / "Views").mkdir(parents=True)
		(self.site / "Views" / "Home.cshtml").write_text("<h1>Hello</h1>\n")
		(self.site / "appsettings.json").write_text('{"a": 1}\n')
		(self.site / "umbraco" / "Logs").mkdir(parents=True)
		(self.site / "umbraco" / "Logs" / "log.json").write_text("x")
		(self.site / "bin").mkdir()
		(self.site / "bin" / "shop.dll").write_bytes(b"\0dll")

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
		# When each was changed, as the disk says: none for the one deleted
		self.assertEqual(site_history.changes(self.site), [
			{"path": "appsettings.json", "state": "deleted", "changed": None}, {"path": "new.js", "state": "added", "changed": changed},
			{"path": "Views/Home.cshtml", "state": "modified", "changed": 1765400000}])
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
		self.assertEqual([item["path"] for item in site_history.changes(self.site)],
			["_publish/Views/Angular.cshtml", "_publish/wwwroot/scripts/site.js"])

	def test_a_history_whose_exclude_list_changed_starts_again_from_what_it_takes_in_now(self):
		"""After an update that keeps more (the main site's _publish), what it takes in is not listed as changed"""
		site_history.ensure(self.site)
		(self.site / "_publish").mkdir()
		(self.site / "_publish" / "page.cshtml").write_text("x\n")
		exclude = os.path.join(site_history.git_dir(self.site), "info", "exclude")
		with open(exclude, "a", encoding="utf-8") as out:
			out.write("_publish/\n")
		self.assertFalse(site_history.ensure(self.site))
		self.assertEqual(site_history.changes(self.site), [])
		self.assertEqual([item["reason"] for item in site_history.snapshots(self.site)], ["start", "start"])
		# One kept before that is left out now (uSync, 1.0.282) is no longer followed: changed, it is not listed
		(self.site / "uSync").mkdir()
		(self.site / "uSync" / "a.config").write_text("one\n")
		site_history.snapshot(self.site, "auto")
		with open(exclude, "a", encoding="utf-8") as out:
			out.write("# older\n")
		self.assertFalse(site_history.ensure(self.site))
		(self.site / "uSync" / "a.config").write_text("two\n")
		self.assertEqual(site_history.changes(self.site), [])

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


if __name__ == "__main__":
	unittest.main()
