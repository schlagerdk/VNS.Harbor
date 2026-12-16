"""Packages from nuget.org in Settings, Packages: the version a site gets (lib/online_packages.py), what is chosen for them
(lib/local_packages.py) and the sites kept up to date each night (harbor/sites/auto_packages.py)"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "lib"), str(ROOT / "tests")]

import local_packages  # noqa: E402
import online_packages  # noqa: E402
from harbor.core.system import RecordingSystem, Stop  # noqa: E402
from harbor.install import uninstall  # noqa: E402
from harbor.sites import auto_packages, create  # noqa: E402
from test_local_packages import nupkg  # noqa: E402


def entry(version, groups, listed=True, name="x"):
	return {"catalogEntry": {"id": name, "version": version, "listed": listed, "description": "What it is", "dependencyGroups": [
		{"targetFramework": framework, "dependencies": [{"id": each, "range": versions} for each, versions in needs.items()]} for framework, needs in groups.items()]}}


# As nuget.org has them: uSync itself names no Umbraco, its own packages do
NUGET = {
	"usync": [entry(version, {framework: {"uSync.BackOffice": f"[{version}, )"}}, name="uSync") for version, framework in
	          (("17.0.4", "net10.0"), ("18.3.5", "net10.0"), ("18.4.0", "net10.0"), ("19.0.0-rc1", "net11.0"), ("19.0.1", "net11.0"))],
	"usync.backoffice": [entry(version, {framework: {"Serilog": "[4.0.0, )", "uSync.Core": f"[{version}, )"}}) for version, framework in
	                     (("17.0.4", "net10.0"), ("18.3.5", "net10.0"), ("18.4.0", "net10.0"), ("19.0.1", "net11.0"))],
	"usync.core": [entry(version, {framework: {"Umbraco.Cms.Web.Website": f"[{umbraco}, )"}}) for version, framework, umbraco in
	               (("17.0.4", "net10.0", "17.0.0"), ("18.3.5", "net10.0", "18.3.0"), ("18.4.0", "net10.0", "18.4.0"), ("19.0.1", "net11.0", "19.0.0"))],
	"shop.net": [entry("4.0.0", {"net8.0": {}}, name="Shop.Net"), entry("5.0.0", {"net10.0": {}}, name="Shop.Net")],
	# Needs no Umbraco: for any site on its .NET
	"shop.plain": [entry("4.0.0", {"net8.0": {"Serilog": "[4.0.0, )"}}, name="Shop.Plain")],
	"vns.umbraco": [entry("18.3.3.1", {"net10.0": {"Umbraco.Cms.Web.Website": "[18.3.2, )"}}, name="VNS.Umbraco"), entry("18.4.0", {"net10.0": {"Umbraco.Cms.Web.Website": "[18.4.0, )"}}, name="VNS.Umbraco")],
	# One package for several .NET, each with an Umbraco of its own; its newest is not listed
	"shop.many": [entry("5.0.0", {"net8.0": {"Umbraco.Cms.Core": "[13.0.0, 14.0.0)"}, "net10.0": {"Umbraco.Cms.Core": "[18.0.0, 19.0.0)"}}, name="Shop.Many"), entry("6.0.0", {}, listed=False)],
}


def nuget(url):
	name = url.split("/")[-2]
	if name not in NUGET:
		raise OSError("not there")
	return {"items": [{"items": NUGET[name]}]}


class Case(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		self.feed = self.root / "var/lib/harbor/nuget"
		self.settings = self.root / "var/lib/harbor/packages.json"
		self.settings.parent.mkdir(parents=True)
		self.system = RecordingSystem(root=self.root)
		self.answers(online_packages)
		# harbor loads lib's modules itself
		for where, attribute in ((create, "library"), (auto_packages, "helper")):
			patched = mock.patch.object(where, attribute, side_effect=lambda name, real=getattr(where, attribute): self.answers(real(name)))
			patched.start()
			self.addCleanup(patched.stop)

	def answers(self, module, how=nuget):
		if hasattr(module, "_kept"):
			module._kept.clear()
			module._nuget._nuget_json = mock.Mock(side_effect=how)
			self.asked = module._nuget._nuget_json
		return module

	def site(self, name, packages, umbraco="18.3.3", framework="net10.0"):
		path = self.root / "var/www" / name / "Shop.csproj"
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(f'<Project><PropertyGroup><TargetFramework>{framework}</TargetFramework></PropertyGroup><ItemGroup><PackageReference Include="Umbraco.Cms" Version="{umbraco}" />'
		                + "".join(f'<PackageReference Include="{each}" Version="{version}" />' for each, version in packages.items()) + "</ItemGroup></Project>\n")
		return path


class NewestTests(Case):
	def test_the_newest_by_what_the_package_needs(self):
		newest = online_packages.newest
		self.assertEqual([newest("uSync", umbraco, framework) for umbraco, framework in (("17.1.0", "net10.0"), ("18.3.3", "net10.0"), ("18.4.0", "net10.0"), ("19.0.1", "net11.0"))],
		                 ["17.0.4", "18.3.5", "18.4.0", "19.0.1"])
		# Its number says 18, and it is for a newer Umbraco 18 than the site's
		self.assertEqual(newest("VNS.Umbraco", "18.3.3", "net10.0"), "18.3.3.1")
		self.assertEqual((newest("Shop.Many", "18.4.0", "net10.0"), newest("Shop.Many", "13.5.0", "net8.0"), newest("Shop.Many", "17.0.0", "net10.0")), ("5.0.0", "5.0.0", ""))
		self.assertEqual((newest("uSync", "19.0.1", "net11.0", 18), newest("uSync", "18.4.0", "net10.0", 16)), ("18.4.0", ""))

	def test_one_that_is_here_is_never_asked_of_nuget(self):
		"""Somebody else's package by the same name there would be built into the site"""
		nupkg(self.feed, "1.0.0", "", name="uSync")
		self.asked.reset_mock()
		self.assertEqual(online_packages.version_for("uSync", "18.4.0", "net10.0", folder=self.feed), "1.0.0")
		self.assertEqual(online_packages.version_for("Shop.Gone", "18.4.0", "net10.0", online=False, folder=self.feed), "")
		self.asked.assert_not_called()

	def test_what_is_shown_of_it(self):
		found = online_packages.about("usync")
		self.assertEqual((found["name"], found["version"], found["umbraco"], found["framework"]), ("uSync", "19.0.1", "19.0.0 or newer", "net11.0"))

	def test_umbraco_itself_is_not_one_to_choose(self):
		self.assertEqual([local_packages.is_umbraco(name) for name in ("Umbraco.Cms", "umbraco.cms.core", "Umbraco.Templates", "Umbraco.Forms", "Umbraco.Cms.Integrations.Crm", "Umbraco.CmsTools")],
		                 [True, True, True, False, False, False])


class ChosenTests(Case):
	def test_as_before_until_something_is_chosen(self):
		self.assertEqual([(item["name"], item["auto"]) for item in local_packages.for_new_sites(self.settings)], [("VNS.Umbraco", False), ("uSync", False)])
		local_packages.choose("Shop.Many", self.settings, self.feed, online=True, new_sites=True)
		local_packages.choose("usync", self.settings, self.feed, new_sites=False)
		self.assertEqual([item["name"] for item in local_packages.for_new_sites(self.settings)], ["VNS.Umbraco", "Shop.Many"])
		# Taken off, a standard one does not come back
		local_packages.forget("vns.umbraco", self.settings)
		self.assertEqual(sorted(local_packages.chosen(self.settings)), ["shop.many", "usync"])
		with self.assertRaises(ValueError):
			local_packages.choose("Shop.Other", self.settings, self.feed, new_sites=True)

	def test_the_page_has_them_with_the_sites_on_each(self):
		self.site("shop.dk", {"uSync": "18.3.5"})
		found = {item["name"]: item for item in local_packages.overview(self.root / "var/www", self.feed, self.root / "own", self.settings)}
		self.assertEqual((found["uSync"]["online"], found["uSync"]["new_sites"], found["uSync"]["versions"], found["uSync"]["uses"]), (True, True, [], [{"site": "shop.dk", "version": "18.3.5", "locked": False}]))

	def create(self, version="18.3.3"):
		creation = create.Creation(self.system, ["x.dk", "csharp", "umbraco", version, "X", "x.dk", "_publish", "Release", "n"])
		return creation.chosen_packages(), creation.left_out

	def test_what_a_new_site_gets(self):
		self.assertEqual(self.create(), ([("VNS.Umbraco", "18.3.3.1"), ("uSync", "18.3.5")], []))
		local_packages.choose("Shop.Many", self.settings, self.feed, online=True, new_sites=True)
		self.assertEqual(self.create()[0][-1], ("Shop.Many", "5.0.0"))
		local_packages.choose("Shop.Gone", self.settings, self.feed, online=True, new_sites=True)
		found, left_out = self.create()
		self.assertNotIn("Shop.Gone", dict(found))
		self.assertIn("nuget.org could not be asked", left_out[0])

	def test_a_standard_one_is_tried_also_when_nuget_does_not_answer(self):
		with mock.patch.object(create, "library", side_effect=lambda name, real=create.library: self.answers(real(name), OSError("away"))):
			self.assertEqual(self.create(), ([("VNS.Umbraco", ""), ("uSync", "")], []))


class AutoUpdateTests(Case):
	def setUp(self):
		super().setUp()
		for name in ("uSync", "Shop.Many"):
			local_packages.choose(name, self.settings, self.feed, online=True, auto=True)

	def test_only_the_sites_that_have_it_within_the_major_version(self):
		changed = self.site("a.dk", {"uSync": "18.3.1", "VNS.Umbraco": "18.3.3"})
		left = [self.site("b.dk", {"uSync": "17.0.1"}, "18.4.0"), self.site("c.dk", {}), self.site("d.dk", {"uSync": "18.*"}), self.site("e.dk", {"uSync": "18.3.1"}), self.site("f.dk", {"uSync": "18.3.5"})]
		# A version alone in Directory.Packages.props, which the project does not ask for
		(left[1].parent / "Directory.Packages.props").write_text('<Project><ItemGroup><PackageVersion Include="uSync" Version="18.3.1" /></ItemGroup></Project>')
		lock = self.root / "var/lib/harbor/sites/e.dk/locked.json"
		lock.parent.mkdir(parents=True)
		lock.write_text("{}")
		before = [path.read_text() for path in left]
		auto_packages.run(self.system, dry_run=True)
		self.assertIn("18.3.1", changed.read_text())
		self.assertEqual(auto_packages.run(self.system), 0)
		# uSync 17 stays 17 on Umbraco 18.4: 17.0.4 asks for Umbraco 17 or newer, so it fits
		self.assertIn('Include="uSync" Version="17.0.4"', left[0].read_text())
		self.assertEqual([path.read_text() for path in left[1:]], before[1:])
		self.assertIn('Include="uSync" Version="18.3.5"', changed.read_text())
		self.assertIn('Include="VNS.Umbraco" Version="18.3.3"', changed.read_text())
		self.assertEqual(self.system.commands, [])
		self.assertIn("Locked, so left as they are: e.dk.", self.system.said)
		last = auto_packages.status(self.system)["last"]
		self.assertEqual(([item["site"] for item in last["changed"]], last["locked"]), (["a.dk", "b.dk"], ["e.dk"]))

	def test_one_package_updated_by_hand_without_auto_update(self):
		project = self.site("a.dk", {"uSync": "18.3.1", "VNS.Umbraco": "18.3.3"})
		found, failed = auto_packages.behind(self.system, "vns.umbraco")
		self.assertEqual(([(item["site"], item["latest"], item["locked"]) for item in found], failed), ([("a.dk", "18.3.3.1", False)], []))
		auto_packages.run(self.system, package="VNS.Umbraco")
		self.assertIn('Include="VNS.Umbraco" Version="18.3.3.1"', project.read_text())
		self.assertIn('Include="uSync" Version="18.3.1"', project.read_text())
		# The night's own run is what Auto update shows
		self.assertIsNone(auto_packages.status(self.system)["last"])

	def test_added_to_the_sites_chosen(self):
		chosen, other, has = self.site("a.dk", {}), self.site("b.dk", {}), self.site("c.dk", {"uSync": "18.3.1"})
		locked = self.site("d.dk", {}, "18.4.0")
		self.site("e.dk", {}, "15.0.0", "net9.0")
		plain = self.root / "var/www/f.dk/Shop.csproj"
		plain.parent.mkdir()
		plain.write_text("<Project><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>")
		lock = self.root / "var/lib/harbor/sites/d.dk/locked.json"
		lock.parent.mkdir(parents=True)
		lock.write_text("{}")
		# No site that has it, none it does not fit, and none without Umbraco, as it needs one
		found, failed = auto_packages.lacking(self.system, "uSync")
		self.assertEqual(([(item["site"], item["latest"], item["locked"]) for item in found], failed), ([("a.dk", "18.3.5", False), ("b.dk", "18.3.5", False), ("d.dk", "18.4.0", True)], []))
		before = [path.read_text() for path in (other, has, locked)]
		auto_packages.add(self.system, "uSync", ["a.dk"])
		self.assertIn('Include="uSync" Version="18.3.5"', chosen.read_text())
		self.assertEqual(auto_packages.read_state(self.system)["waiting"][0]["to"], "18.3.5")
		with self.assertRaises(Stop):
			auto_packages.add(self.system, "uSync", ["c.dk", "d.dk"])
		self.assertEqual([path.read_text() for path in (other, has, locked)], before)
		self.assertEqual(self.system.commands, [])

	def test_added_with_both_choices_off_also_to_a_site_without_umbraco(self):
		self.site("a.dk", {})
		plain = self.root / "var/www/f.dk/Shop.csproj"
		plain.parent.mkdir()
		plain.write_text("<Project><PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup></Project>")
		local_packages.choose("Shop.Plain", self.settings, self.feed, online=True, new_sites=False, auto=False)
		self.assertEqual([(item["site"], item["latest"]) for item in auto_packages.lacking(self.system, "Shop.Plain")[0]], [("a.dk", "4.0.0"), ("f.dk", "4.0.0")])
		auto_packages.add(self.system, "Shop.Plain", ["f.dk"])
		self.assertIn('Include="Shop.Plain" Version="4.0.0"', plain.read_text())

	def test_harbors_own_is_always_updated_and_never_removed(self):
		for version in ("18.4.0.10", "18.4.0.11"):
			nupkg(self.feed, version)
		project = self.site("a.dk", {"VNS.Harbor": "18.4.0.10"}, "18.4.0")
		without = self.site("b.dk", {}, "18.4.0")
		before = without.read_text()
		with self.assertRaisesRegex(Stop, "part of Harbor"):
			auto_packages.remove(self.system, "vns.harbor", ["a.dk"])
		self.assertIn('Include="VNS.Harbor" Version="18.4.0.10"', project.read_text())
		auto_packages.run(self.system)
		self.assertIn('Include="VNS.Harbor" Version="18.4.0.11"', project.read_text())
		self.assertNotEqual(without.read_text(), before)
		self.assertIn('Include="VNS.Harbor" Version="18.4.0.11"', without.read_text())
		self.assertIn(("b.dk", "", "18.4.0.11"), [(item["site"], item["from"], item["to"]) for item in auto_packages.read_state(self.system)["waiting"]])

	def test_why_a_site_stays_on_the_version_it_has(self):
		# Umbraco too old for the newest, its .NET too old, a new major version that fits, the newest, and one that is behind
		for site, packages, umbraco, framework in (("a.dk", {"uSync": "18.4.0"}, "18.4.0", "net10.0"), ("b.dk", {"Shop.Net": "4.0.0"}, "18.4.0", "net8.0"), ("c.dk", {"Shop.Net": "4.0.0"}, "18.4.0", "net10.0"),
		                                           ("d.dk", {"Shop.Net": "5.0.0"}, "18.4.0", "net10.0"), ("e.dk", {"uSync": "18.3.5"}, "18.4.0", "net10.0")):
			self.site(site, packages, umbraco, framework)
		for name in ("uSync", "Shop.Net"):
			local_packages.choose(name, self.settings, self.feed, online=True)
		held = lambda name: [(item["site"], item["newest"], item["why"]) for item in auto_packages.held_back(self.system, name)]
		self.assertEqual(held("uSync"), [("a.dk", "19.0.1", "umbraco")])
		self.assertEqual(held("Shop.Net"), [("b.dk", "5.0.0", "framework"), ("c.dk", "5.0.0", "major")])

	def test_listed_for_a_sites_add_package(self):
		project = self.site("a.dk", {"VNS.Umbraco": "18.3.3"})
		for name in ("uSync", "VNS.Umbraco", "Shop.Plain", "Shop.Gone"):
			local_packages.choose(name, self.settings, self.feed, online=True)
		found = {item["name"]: item["version"] for item in online_packages.for_project(project, self.feed, self.settings)}
		self.assertEqual(found, {"uSync": "18.3.5", "Shop.Many": "5.0.0", "Shop.Plain": "4.0.0", "Shop.Gone": None})
		old = self.site("b.dk", {}, "15.0.0", "net9.0")
		self.assertEqual({item["name"]: item["version"] for item in online_packages.for_project(old, self.feed, self.settings)}["uSync"], "")

	def test_removed_from_the_sites_chosen(self):
		chosen, other, locked = (self.site(name, {"uSync": "18.3.1", "VNS.Umbraco": "18.3.3"}) for name in ("a.dk", "b.dk", "c.dk"))
		lock = self.root / "var/lib/harbor/sites/c.dk/locked.main.json"
		lock.parent.mkdir(parents=True)
		lock.write_text("{}")
		before = [path.read_text() for path in (other, locked)]
		status = local_packages._versions
		status.record(chosen.parent, "test", status.fingerprint(chosen.parent))
		os.utime(status.status_path(chosen.parent, "test.json"), (1, 1))
		with self.assertRaisesRegex(Stop, "c.dk"):
			auto_packages.remove(self.system, "usync", ["a.dk", "c.dk"])
		self.assertNotIn("uSync", chosen.read_text())
		self.assertIn('Include="VNS.Umbraco" Version="18.3.3"', chosen.read_text())
		self.assertEqual([path.read_text() for path in (other, locked)], before)
		waiting = lambda: local_packages.waiting(self.root / "var/www", lambda root: ["test"], self.system.path(local_packages.STATE))
		self.assertEqual(waiting(), [{"site": "a.dk", "package": "usync", "from": "18.3.1", "to": ""}])
		# Back in again by hand: nothing of it waits
		self.site("a.dk", {"uSync": "18.3.1"})
		self.assertEqual(waiting(), [])

	def test_nuget_away_is_said_and_nothing_changed(self):
		project = self.site("a.dk", {"uSync": "18.3.1"})
		before = project.read_text()
		with mock.patch.object(auto_packages, "helper", side_effect=lambda name, real=auto_packages.helper: self.answers(real(name), OSError("away"))), self.assertRaises(Stop):
			auto_packages.run(self.system)
		self.assertEqual(project.read_text(), before)
		self.assertIn("away", auto_packages.status(self.system)["last"]["failed"][0]["error"])

	def test_waits_until_it_is_published(self):
		project = self.site("a.dk", {"uSync": "18.3.1"})
		root, web = project.parent, self.root / "var/www"
		status = local_packages._versions
		status.record(root, "test", status.fingerprint(root))
		os.utime(status.status_path(root, "test.json"), (1, 1))
		waiting = lambda: local_packages.waiting(web, lambda root: ["test"], self.system.path(local_packages.STATE))
		auto_packages.run(self.system)
		self.assertEqual(waiting(), [{"site": "a.dk", "package": "uSync", "from": "18.3.1", "to": "18.3.5"}])
		# Published, and the project changed again after it: the new version is in use
		later = auto_packages.read_state(self.system)["waiting"][0]["at"] + 5
		status.record(root, "test", status.fingerprint(root))
		os.utime(status.status_path(root, "test.json"), (later, later))
		self.assertEqual(waiting(), [])
		project.write_text(project.read_text() + "<!-- -->")
		self.assertEqual(waiting(), [])
		# Twice before a publish: from the version it runs
		auto_packages.waiting(self.system, [{"site": "a.dk", "package": "uSync", "from": "18.3.5", "to": "18.4.0"}])
		self.assertEqual(auto_packages.read_state(self.system)["waiting"][0]["from"], "18.3.1")

	def test_the_job_comes_and_goes_with_harbor(self):
		auto_packages.install(self.system)
		cron = (self.root / "etc/cron.d/vns-auto-packages").read_text()
		self.assertIn("server auto-packages run", cron)
		self.assertIn(str(auto_packages.CRON), uninstall.GONE)
		self.assertIn('"auto-packages", "install"', (ROOT / "harbor/install/update.py").read_text())
		self.assertIn('"auto-packages", "install"', (ROOT / "harbor/server/init.py").read_text())
		self.assertEqual(str(auto_packages.STATE), local_packages.STATE)
		self.assertEqual(json.loads(json.dumps(auto_packages.status(self.system)))["on"], True)


if __name__ == "__main__":
	unittest.main()
