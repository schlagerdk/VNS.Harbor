"""The NuGet packages on the server itself (lib/local_packages.py, harbor/install/packages.py): VNS.Harbor comes with Harbor"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "lib")]

import local_packages  # noqa: E402
import publish_status  # noqa: E402
from harbor.core.system import RecordingSystem  # noqa: E402
from harbor.install import packages, release, uninstall  # noqa: E402
from harbor.sites import create, move  # noqa: E402


def nupkg(folder, version, umbraco="[18.3.1, 19.0.0)", framework="net10.0", name="VNS.Harbor"):
	path = Path(folder) / f"{name}.{version}.nupkg"
	path.parent.mkdir(parents=True, exist_ok=True)
	dependency = f'<dependency id="Umbraco.Cms.Web.Common" version="{umbraco}" />' if umbraco else ""
	with zipfile.ZipFile(path, "w") as archive:
		archive.writestr(f"{name}.nuspec", f'<?xml version="1.0"?><package xmlns="http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"><metadata><id>{name}</id>'
		                 f'<version>{version}</version><dependencies><group targetFramework="{framework}">{dependency}</group></dependencies></metadata></package>')
	return path


def project(folder, umbraco="18.4.0", framework="net10.0", harbor=""):
	path = Path(folder) / "Shop.csproj"
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(f'<Project><PropertyGroup><TargetFramework>{framework}</TargetFramework></PropertyGroup><ItemGroup>'
	                + (f'<PackageReference Include="Umbraco.Cms" Version="{umbraco}" />' if umbraco else "")
	                + (f'<PackageReference Include="VNS.Harbor" Version="{harbor}" />' if harbor else "") + "</ItemGroup></Project>\n")
	return path


class LocalPackageTests(unittest.TestCase):
	def setUp(self):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		self.root = Path(folder.name)
		self.feed = self.root / "var/lib/harbor/nuget"

	def test_ranges_as_nuget_writes_them(self):
		for versions, version, expected in (("[18.3.1, 19.0.0)", "18.3.1", True), ("[18.3.1, 19.0.0)", "19.0.0", False), ("[18.3.1, 19.0.0)", "18.3.0", False),
		                                    ("18.3.1", "20.0.0", True), ("(18.3.1, )", "18.3.1", False), ("(, 18.3.1]", "18.3.1", True), ("[18.3.1]", "18.3.2", False), ("", "1.0", True)):
			self.assertEqual(local_packages.in_range(versions, version), expected, (versions, version))

	def test_the_newest_for_the_projects_umbraco(self):
		for version in ("18.4.0.9", "18.4.0.10", "18.5.0-dev.1"):
			nupkg(self.feed, version)
		nupkg(self.feed, "19.0.0", "[19.0.0, 20.0.0)", "net11.0")
		(self.feed / "broken.1.0.nupkg").write_text("not a zip")
		find = lambda umbraco, framework="": local_packages.newest("vns.harbor", umbraco, framework, self.feed)
		self.assertEqual((find("18.4.0", "net10.0"), find("19.0.1", "net11.0"), find("17.2.0", "net10.0"), find("", "net10.0")), ("18.4.0.10", "19.0.0", "", ""))

	def test_listed_for_a_site_that_lacks_them(self):
		nupkg(self.feed, "18.4.0.10")
		chosen = self.root / "packages.json"
		local_packages.choose("Shop.Online", chosen, self.feed, online=True)
		listed = lambda path: {item["name"]: item["version"] for item in local_packages.listed(path, self.feed, chosen)}
		# nuget.org's is asked of by itself; one that does not fit is there too, without a version
		self.assertEqual(listed(project(self.root / "site"))["VNS.Harbor"], "18.4.0.10")
		self.assertEqual(listed(project(self.root / "plain", umbraco=""))["VNS.Harbor"], "")
		self.assertIsNone(listed(project(self.root / "site"))["Shop.Online"])
		self.assertNotIn("VNS.Harbor", listed(project(self.root / "has", harbor="18.4.0.9")))

	def test_the_umbraco_version_of_central_package_management(self):
		path = project(self.root / "site")
		path.write_text(path.read_text().replace(' Version="18.4.0"', ""))
		(path.parent / "Directory.Packages.props").write_text('<Project><ItemGroup><PackageVersion Include="Umbraco.Cms" Version="18.3.2" /></ItemGroup></Project>')
		self.assertEqual(local_packages.project_needs(path), ("18.3.2", "net10.0"))

	def test_check_offers_the_one_here_and_never_asks_nuget(self):
		"""nuget.org has only the older ones: a newer one here was left out as one for a newer .NET"""
		nupkg(self.feed, "18.4.0.11")
		site = project(self.root / "site", harbor="18.4.0.10")
		found = [{"name": "VNS.Harbor", "current": "18.4.0.10", "latest": "18.4.0.12"}]
		local = mock.Mock(has=lambda name: local_packages.has(name, self.feed), belongs=lambda name: True, project_needs=local_packages.project_needs,
		                  newest=lambda *args: local_packages.newest(*args, folder=self.feed))
		with mock.patch.object(publish_status, "_local_packages", return_value=local), mock.patch.object(publish_status, "_nuget_json", side_effect=AssertionError("asked")):
			self.assertEqual(publish_status.fit_to_frameworks(found, ["net10.0"], project=site), [{**found[0], "latest": "18.4.0.11"}])
			self.assertEqual(publish_status.fit_to_frameworks([{**found[0], "current": "18.4.0.11"}], ["net10.0"], project=site), [])

	def test_check_offers_an_uploaded_one_at_the_newest_of_here_and_nuget(self):
		nupkg(self.feed, "2.0.0", "", name="Shop.Tools")
		site = project(self.root / "site")
		found = [{"name": "Shop.Tools", "current": "1.0.0", "latest": "3.0.0"}]
		local = mock.Mock(has=lambda name: True, belongs=lambda name: False, project_needs=local_packages.project_needs,
		                  newest=lambda *args: local_packages.newest(*args, folder=self.feed))
		for answer, expected in (({"return_value": "2.5.0"}, "2.5.0"), ({"return_value": None}, "2.0.0"), ({"side_effect": OSError("404")}, "2.0.0")):
			with mock.patch.object(publish_status, "_local_packages", return_value=local), mock.patch.object(publish_status, "compatible_latest", **answer):
				self.assertEqual(publish_status.fit_to_frameworks(found, ["net10.0"], project=site), [{**found[0], "latest": expected}])

	def test_uploaded_listed_and_deleted(self):
		own, web, settings, cache = self.root / "own", self.root / "www", self.root / "packages.json", self.root / "cache"
		for folder in (own, self.feed):
			nupkg(folder, "18.4.0.10")
		nupkg(self.feed, "18.4.0.9")
		project(web / "shop.dk", harbor="18.4.0.9")
		upload = nupkg(self.root / "upload", "1.0.0", "", name="Shop.Tools")
		self.assertEqual(local_packages.add(upload, self.feed)["name"], "Shop.Tools")
		# The same again is fine, a version with other contents is not: NuGet keeps the first
		local_packages.add(upload, self.feed)
		with self.assertRaisesRegex(ValueError, "new version"):
			local_packages.add(nupkg(self.root / "upload", "1.0.0", "", "net9.0", name="Shop.Tools"), self.feed)
		(self.root / "no.nupkg").write_text("no")
		with self.assertRaisesRegex(ValueError, "Not a NuGet package"):
			local_packages.add(self.root / "no.nupkg", self.feed)
		local_packages.choose("shop.tools", settings, self.feed, new_sites=True)
		found = local_packages.overview(web, self.feed, own, settings)
		self.assertEqual([(item["name"], item["own"], item["new_sites"], [(each["version"], each["with_harbor"], each["sites"]) for each in item["versions"]]) for item in found if item["versions"]],
		                 [("VNS.Harbor", True, False, [("18.4.0.10", True, []), ("18.4.0.9", False, ["shop.dk"])]), ("Shop.Tools", False, True, [("1.0.0", False, [])])])
		self.assertEqual((found[0]["versions"][0]["umbraco"], found[1]["versions"][0]["umbraco"]), ("18.3.1 up to 19", None))
		remove = lambda name, version: local_packages.remove(name, version, web, self.feed, own, settings, [cache])
		with self.assertRaisesRegex(ValueError, "comes with this Harbor"):
			remove("VNS.Harbor", "18.4.0.10")
		with self.assertRaisesRegex(ValueError, "used by shop.dk"):
			remove("VNS.Harbor", "18.4.0.9")
		(cache / "shop.tools/1.0.0").mkdir(parents=True)
		remove("Shop.Tools", "1.0.0")
		self.assertFalse((cache / "shop.tools").exists())
		self.assertNotIn("shop.tools", local_packages.chosen(settings))
		with self.assertRaises(LookupError):
			remove("Shop.Tools", "1.0.0")

	def test_a_new_site_gets_the_uploaded_ones_that_fit(self):
		settings = self.root / "var/lib/harbor/packages.json"
		nupkg(self.feed, "1.0.0", "", name="Shop.Tools")
		nupkg(self.feed, "19.0.0", "[19.0.0, 20.0.0)", name="Shop.Next")
		for name in ("Shop.Tools", "Shop.Next"):
			local_packages.choose(name, settings, self.feed, new_sites=True)
		for name in local_packages.STANDARD:
			local_packages.forget(name, settings)
		creation = mock.Mock(umbraco_version="18.4.0", dotnet_version="net10.0", system=RecordingSystem(root=self.root), found_packages=None)
		self.assertEqual(create.Creation.chosen_packages(creation), [("Shop.Tools", "1.0.0")])
		# The other is said, and why
		self.assertEqual(len(creation.left_out), 1)
		self.assertIn("Shop.Next was not added, as no version of it fits Umbraco 18.4.0", creation.left_out[0])

	def test_the_sites_follow_harbors_package(self):
		from harbor.sites import follow_package
		web, state = self.root / "var/www", self.root / "var/lib/harbor/sites"
		for version in ("18.4.0.10", "18.4.0.11"):
			nupkg(self.feed, version)
		# Behind, up to date, newer than here, locked, its main site locked alone, any version, without it (gets it), and an Umbraco it has none for
		for site, version, umbraco in (("a.dk", "18.4.0.10", "18.4.0"), ("b.dk", "18.4.0.11", "18.4.0"), ("c.dk", "18.5.0", "18.4.0"), ("d.dk", "18.4.0.10", "18.4.0"),
		                               ("e.dk", "18.4.0.10", "18.4.0"), ("f.dk", "18.*", "18.4.0"), ("g.dk", "", "18.4.0"), ("h.dk", "17.0.6", "17.4.0")):
			project(web / site, umbraco=umbraco, harbor=version)
		for site, file in (("d.dk", "locked.json"), ("e.dk", "locked.main.json")):
			(state / site).mkdir(parents=True)
			(state / site / file).write_text("{}")
		before = {site: (web / site / "Shop.csproj").read_text() for site in "a.dk b.dk c.dk d.dk e.dk f.dk g.dk h.dk".split()}
		system = RecordingSystem(root=self.root)
		with mock.patch.dict("os.environ", {"VNS_WEB_ROOT": "/var/www"}):
			follow_package.update(system, dry_run=True)
			self.assertEqual((web / "a.dk/Shop.csproj").read_text(), before["a.dk"])
			follow_package.update(system)
		self.assertEqual((web / "a.dk/Shop.csproj").read_text(), before["a.dk"].replace("18.4.0.10", "18.4.0.11"))
		self.assertIn('Include="VNS.Harbor" Version="18.4.0.11"', (web / "g.dk/Shop.csproj").read_text())
		for site in set(before) - {"a.dk", "g.dk"}:
			self.assertEqual((web / site / "Shop.csproj").read_text(), before[site], site)
		self.assertIn("Locked, so left as they are: d.dk, e.dk.", system.said)
		# Nothing is built, published or restarted
		self.assertEqual(system.commands, [])

	def test_missing_from_an_umbraco_site(self):
		nupkg(self.feed, "18.4.0.10")
		missing = lambda path: local_packages.missing(path, self.feed)
		self.assertEqual(missing(project(self.root / "site")), "18.4.0.10")
		self.assertEqual([missing(project(self.root / "has", harbor="18.*")), missing(project(self.root / "plain", umbraco="")), missing(project(self.root / "old", umbraco="17.4.0"))], ["", "", ""])
		# Given to every project from above: not named twice
		(self.root / "site/Directory.Build.props").write_text('<Project><ItemGroup><PackageReference Include="VNS.Harbor" Version="18.4.0.9" /></ItemGroup></Project>')
		self.assertEqual(missing(self.root / "site/Shop.csproj"), "")

	def test_put_back_before_a_publish(self):
		import publish_status
		nupkg(self.feed, "18.4.0.10")
		sites = self.root / "sites"
		local = mock.Mock(wraps=local_packages, HARBOR_PACKAGE="VNS.Harbor", missing=lambda path: local_packages.missing(path, self.feed), locked=lambda site: local_packages.locked(site, sites))
		site, shut = project(self.root / "a.dk"), project(self.root / "b.dk")
		(sites / "b.dk").mkdir(parents=True)
		(sites / "b.dk/locked.json").write_text("{}")
		before = shut.read_text()
		with mock.patch.object(publish_status, "_local_packages", return_value=local), mock.patch("builtins.print"):
			self.assertEqual(publish_status.run_publish(site.parent, "test", ["true"]), 0)
			publish_status.with_harbor_package(shut.parent)
		self.assertIn('Include="VNS.Harbor" Version="18.4.0.10"', site.read_text())
		self.assertEqual(shut.read_text(), before)
		# Recorded as published with it: nothing is left to publish
		self.assertEqual(json.loads(publish_status.status_path(site.parent, "test.json").read_text())["fingerprint"], publish_status.fingerprint(site.parent))

	def test_installed_beside_the_earlier_ones(self):
		nupkg(self.feed, "18.4.0.9")
		source = self.root / "release/packages"
		nupkg(source, "18.4.0.10")
		system = RecordingSystem(root=self.root)
		packages.install(system, source)
		packages.install(system, source)
		self.assertEqual(sorted(path.name for path in self.feed.iterdir()), ["VNS.Harbor.18.4.0.10.nupkg", "VNS.Harbor.18.4.0.9.nupkg"])
		self.assertEqual(len(system.said), 1)
		self.assertIn('value="/var/lib/harbor/nuget"', (self.root / packages.SOURCE.lstrip("/")).read_text())
		# The source goes before its folder, or no site on the server could be restored
		self.assertLess(uninstall.GONE.index(packages.SOURCE), uninstall.GONE.index("/var/lib/harbor"))
		self.assertEqual(local_packages.FEED, packages.FEED)

	def test_a_new_site_takes_the_one_here(self):
		system = RecordingSystem(root=self.root)
		self.assertIsNone(create.local_package_version(system, "VNS.Harbor", "18.4.0"))
		nupkg(self.feed, "18.4.0.10")
		self.assertEqual(create.local_package_version(system, "VNS.Harbor", "18.4.0"), "18.4.0.10")
		self.assertEqual(create.local_package_version(system, "VNS.Harbor", "19.0.0"), "")

	def test_a_moved_site_takes_its_own_version_along(self):
		for version in ("18.4.0.9", "18.4.0.10"):
			nupkg(self.feed, version)
		project(self.root / "var/www/shop.dk", harbor="18.4.0.9")
		self.assertEqual(move.local_packages_of(RecordingSystem(root=self.root), ["/var/www/shop.dk"]), ["/var/lib/harbor/nuget/VNS.Harbor.18.4.0.9.nupkg"])

	def test_a_release_brings_a_package_that_is_what_it_says(self):
		self.assertIn("packages", release.PARTS)
		found = local_packages.packages(ROOT / "packages")
		self.assertTrue(found)
		self.assertEqual({Path(item["file"]).name for item in found}, {f'{item["name"]}.{item["version"]}.nupkg' for item in found})
		self.assertEqual(set(json.loads((ROOT / "packages/sources.json").read_text())), {Path(item["file"]).name for item in found})


if __name__ == "__main__":
	unittest.main()
