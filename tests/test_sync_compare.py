"""harbor/environments/compare.py: what a settings sync would change on its destination, file by file"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harbor.core.system import System  # noqa: E402
from harbor.environments import compare  # noqa: E402


def real_rsync():
	"""rsync itself (macOS has openrsync, which has no --out-format)"""
	if not shutil.which("rsync"):
		return False
	said = subprocess.run(["rsync", "--version"], capture_output=True, text=True).stdout
	return said.startswith("rsync")


def write(folder, files):
	for name, text in files.items():
		(folder / name).parent.mkdir(parents=True, exist_ok=True)
		(folder / name).write_text(text)


class ParseTests(unittest.TestCase):
	def test_only_files_whose_contents_differ_are_changes(self):
		output = "\n".join([
			"cd+++++++++ uSync/v18/DataTypes/",
			">f+++++++++ uSync/v18/DataTypes/new.config",
			">fcst...... Views/Home.cshtml",
			"<fc.t...... Views/Remote.cshtml",
			".f..t...... Views/Same.cshtml",
			".f...po.... Views/Owner.cshtml",
			"*deleting   Views/Gone.cshtml",
			"*deleting   Views/Old/",
		])
		self.assertEqual(compare._changes(output), [
			{"path": "uSync/v18/DataTypes/new.config", "state": "added"},
			{"path": "Views/Home.cshtml", "state": "changed"},
			{"path": "Views/Remote.cshtml", "state": "changed"},
			{"path": "Views/Gone.cshtml", "state": "deleted"},
		])

	def test_the_filters_take_what_a_sync_takes_and_nothing_else(self):
		rules = compare._filters(["uSync/v18/DataTypes", "Views", "wwwroot/css"], ["uSync/v18/usync.config"])
		self.assertEqual(rules, ["--include=/uSync/", "--include=/uSync/v18/", "--include=/wwwroot/", "--include=/uSync/v18/DataTypes/***",
								 "--include=/Views/***", "--include=/wwwroot/css/***", "--include=/uSync/v18/usync.config", "--exclude=*"])

	def test_only_a_file_a_sync_takes_is_shown(self):
		for path in ("Views/Home.cshtml", "uSync/v18/DataTypes/a.config", "uSync/v18/usync.config", "wwwroot/scripts/main.js",
					 "uSync/v18/Content/home.config", "uSync/v18/Media/logo.config", "wwwroot/media/ab/logo.png"):
			self.assertTrue(compare.SYNCED.fullmatch(path), path)
		for path in ("appsettings.json", "uSync/v18/Members/a.config", "wwwroot/js/a.js", "Views"):
			self.assertFalse(compare.SYNCED.fullmatch(path), path)
		with self.assertRaises(compare.Unknown):
			compare.pair(None, None, "main", "prod", "Views/../appsettings.json")

	def test_a_usync_file_is_named_by_what_it_is(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		source = Path(folder.name)
		write(source, {
			"uSync/v18/DataTypes/a.config": '<?xml version="1.0"?><DataType Key="a" Alias="Richtext editor"><Info><Name>Richtext editor</Name></Info></DataType>',
			"uSync/v18/ContentTypes/b.config": '<ContentType Key="b" Alias="contactForm"><Info><Name>Contact Form</Name><IsElement>true</IsElement></Info></ContentType>',
			"uSync/v18/Templates/c.config": '<Template Key="c" Alias="Website"><Name>Website</Name></Template>',
		})
		self.assertEqual(compare._name(source, "uSync/v18/DataTypes/a.config"), ("Data type", "Richtext editor"))
		self.assertEqual(compare._name(source, "uSync/v18/ContentTypes/b.config"), ("Element type", "Contact Form"))
		self.assertEqual(compare._name(source, "uSync/v18/Templates/c.config"), ("Template", "Website"))
		self.assertEqual(compare._name(source, "uSync/v18/DataTypes/gone.config", read=False), ("Data type", ""))
		self.assertEqual(compare._name(source, "Views/Home.cshtml"), ("", ""))

	def test_each_file_by_a_key_of_what_it_is(self):
		"""The lists group by it, and Umbraco says it in its user's language: Document type came in English"""
		for path, kind, key in (("uSync/v18/ContentTypes/a.config", "Element type", "elementType"), ("uSync/v18/DataTypes/b.config", "Data type", "dataType"),
								("uSync/v18/Templates/c.config", "Template", "template"), ("Views/Website.cshtml", "", "template"),
								("Views/Partials/grid/a.cshtml", "", "partialView"), ("wwwroot/scripts/main.js", "", "script"),
								("wwwroot/css/site.css", "", "stylesheet"), ("wwwroot/media/ab/logo.png", "", "mediaFile"), ("Views/Shared/x.cshtml", "", "view")):
			self.assertEqual(compare._type(path, kind), key, path)


@unittest.skipUnless(real_rsync(), "Needs rsync itself")
class DifferencesTests(unittest.TestCase):
	"""A site whose settings were said to wait for a sync, while its destination had the same files (a publish, an
	Umbraco upgrade on both): what differs is told by the files themselves"""

	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.source, self.destination = Path(folder.name, "test"), Path(folder.name, "prod")
		files = {"uSync/v18/DataTypes/a.config": "<DataType><Info><Name>Text</Name></Info></DataType>", "uSync/v18/usync.config": "<c/>",
				 "uSync/v18/Content/home.config": "<home/>", "Views/Home.cshtml": "<h1>Home</h1>", "wwwroot/css/site.css": "body {}"}
		write(self.source, files)
		write(self.destination, files)
		folders = {"main": str(self.source), "prod": str(self.destination)}
		patcher = mock.patch.object(compare, "_where", lambda system, site, site_id: ("local", folders[site_id]))
		patcher.start()
		self.addCleanup(patcher.stop)

	def found(self):
		return compare.differences(System(), None, "main", "prod")

	def test_the_same_print_only_where_the_same_files_hold_the_same(self):
		"""One What differs for all environments, where they differ in the same: the same count is not enough"""
		both = []
		for text in ("<h1>Old</h1>", "<h1>Old</h1>\r\n", "<h1>Older</h1>"):
			(self.destination / "Views/Home.cshtml").write_bytes(text.encode())
			both.append(compare.differs(System(), None, "main", "prod"))
		self.assertEqual([count for count, _print in both], [1, 1, 1])
		self.assertTrue(both[0][1])
		self.assertEqual(both[0][1], both[1][1])
		self.assertNotEqual(both[0][1], both[2][1])
		self.assertEqual(compare.print_of([{"path": "a", "state": "changed", "was": ""}]), "")

	def test_the_same_files_differ_in_nothing(self):
		(self.destination / "Views/Home.cshtml").touch()
		# Only a BOM, CRLF or the last line break: the same lines, which the diff showed as the same
		(self.destination / "wwwroot/css/site.css").write_bytes(b"\xef\xbb\xbfbody {}\r\n")
		(self.destination / "uSync/v18/DataTypes/a.config").write_text("<DataType><Info><Name>Text</Name></Info></DataType>\n")
		self.assertEqual(self.found(), [])
		self.assertEqual(compare.differs(System(), None, "main", "prod")[0], 0)

	def test_what_a_sync_would_add_change_and_delete(self):
		# uSync's own usync.config is sent, never listed (an upgrade of uSync rewrites it)
		write(self.source, {"Views/Home.cshtml": "<h1>Welcome</h1>", "uSync/v18/DataTypes/b.config": "<DataType><Info><Name>New</Name></Info></DataType>",
							"uSync/v18/usync.config": "<c upgraded/>"})
		write(self.destination, {"Views/Old.cshtml": "old", "uSync/v18/Content/page.config": "<page/>", "wwwroot/media/a.png": "png",
								 "appsettings.json": "{}", "uSync/v18/DataTypes/gone.config": "<DataType><Info><Name>Old picker</Name></Info></DataType>"})
		self.assertEqual([(item["path"], item["state"], item["name"]) for item in self.found()], [
			("Views/Home.cshtml", "changed", ""),
			("Views/Old.cshtml", "deleted", ""),
			("uSync/v18/DataTypes/b.config", "added", "New"),
			# Deleted there: named by what it is there
			("uSync/v18/DataTypes/gone.config", "deleted", "Old picker"),
		])
		self.assertEqual(compare.differs(System(), None, "main", "prod")[0], 4)
		# Nothing is changed by looking
		self.assertEqual((self.destination / "Views/Home.cshtml").read_text(), "<h1>Home</h1>")
		self.assertTrue((self.destination / "Views/Old.cshtml").is_file())

	def test_data_is_merged_so_nothing_is_deleted(self):
		"""A data sync adds and updates content and media, never deletes: what only the destination has is no difference"""
		write(self.source, {"uSync/v18/Content/home.config": '<Content Alias="Home"><Info><Path>/Home</Path></Info></Content>',
							"uSync/v18/Content/about.config": '<Content Alias="About"><Info><Path>/Home/About</Path></Info></Content>',
							"wwwroot/media/ab/logo.png": "png", "Views/Home.cshtml": "<h1>Not data</h1>"})
		write(self.destination, {"uSync/v18/Content/page.config": "<page/>", "wwwroot/media/cd/old.png": "old"})
		found = compare.differences(System(), None, "main", "prod", "content,media")
		self.assertEqual([(item["path"], item["state"], item["kind"], item["name"]) for item in found], [
			("uSync/v18/Content/about.config", "added", "Content", "/Home/About"),
			("uSync/v18/Content/home.config", "changed", "Content", "/Home"),
			("wwwroot/media/ab/logo.png", "added", "", ""),
		])
		self.assertEqual(compare.differs(System(), None, "main", "prod", "media")[0], 1)

	def test_each_file_beside_what_the_destination_has(self):
		write(self.source, {"Views/Home.cshtml": "<h1>Welcome</h1>"})
		found = compare.pair(System(), None, "main", "prod", "/Views/Home.cshtml")
		self.assertEqual(found, {"before": "<h1>Home</h1>", "after": "<h1>Welcome</h1>", "binary": False})
		self.assertIsNone(compare.pair(System(), None, "main", "prod", "Views/New.cshtml")["before"])


if __name__ == "__main__":
	unittest.main()
