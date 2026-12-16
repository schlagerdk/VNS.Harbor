"""A NuGet package added without a version gets the newest stable one from nuget.org that runs on the project's .NET,
never Version="*\""""
import ast
import gzip
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import urllib.parse
import urllib.request

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin/app.py"


class BadRequest(Exception):
    pass


def abort(code, message):
    raise BadRequest(message)


def entry(version, *frameworks, listed=True):
    return {"catalogEntry": {"version": version, "listed": listed,
                             "dependencyGroups": [{"targetFramework": framework} for framework in frameworks]}}


class NewestVersionTests(unittest.TestCase):
    def setUp(self):
        source = APP.read_text()
        wanted = ("framework_of", "framework_fits", "package_version_key", "newest_package_version")
        tree = ast.parse(source)
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        version = next(node for node in tree.body if isinstance(node, ast.Assign)
                       and any(getattr(target, "id", "") == "VERSION_RE" for target in node.targets))
        self.ns = {"urllib": urllib, "json": json, "re": re, "gzip": gzip, "abort": abort, "app": mock.Mock(), "_local_packages": mock.Mock(has=lambda name: False)}
        exec(compile(ast.Module(body=[version, *nodes], type_ignores=[]), "app", "exec"), self.ns)
        self.source = source
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder)
        self.project = os.path.join(folder, "Site.csproj")
        Path(self.project).write_text('<Project Sdk="Microsoft.NET.Sdk.Web">\n\t<PropertyGroup>\n'
                                      '\t\t<TargetFramework>net10.0</TargetFramework>\n\t</PropertyGroup>\n</Project>\n')

    def answer(self, pages):
        """nuget.org's registration: pages by URL, gzipped as it sends them"""
        def opened(request, timeout=0):
            body = gzip.compress(json.dumps(pages[request.full_url]).encode())
            return mock.MagicMock(__enter__=lambda self: mock.Mock(read=lambda size: body, headers={}))
        return mock.patch.object(urllib.request, "urlopen", side_effect=opened)

    INDEX = "https://api.nuget.org/v3/registration5-gz-semver2/umbraco.forms/index.json"
    PAGE = "https://api.nuget.org/v3/registration5-gz-semver2/umbraco.forms/page/17.6.0/19.0.0.json"

    def forms(self):
        return {self.INDEX: {"items": [{"items": [entry("16.0.0", "net9.0"), entry("17.0.0", "net10.0")]},
                                       {"@id": self.PAGE}]},
                self.PAGE: {"items": [entry("18.3.1", "net10.0"), entry("18.3.2", "net10.0"),
                                      entry("18.4.0-rc", "net10.0"), entry("19.0.0-rc1", "net11.0"), entry("19.0.0", "net11.0")]}}

    def test_the_newest_for_the_projects_dotnet(self):
        # Umbraco.Forms 19 is for .NET 11: a site on .NET 10 gets 18.3.2, as the newest stable for it
        with self.answer(self.forms()):
            self.assertEqual(self.ns["newest_package_version"]("Umbraco.Forms", self.project), "18.3.2")

    def test_the_newest_stable_without_a_project(self):
        with self.answer(self.forms()):
            self.assertEqual(self.ns["newest_package_version"]("Umbraco.Forms"), "19.0.0")

    def test_a_package_on_the_server_itself_is_taken_from_there(self):
        # VNS.Harbor comes with Harbor: nuget.org is not asked
        local = mock.Mock(has=lambda name: name == "VNS.Harbor", project_needs=lambda project: ("18.4.0", "net10.0"), newest=mock.Mock(return_value="18.4.0.11"))
        self.ns["_local_packages"] = local
        with mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("asked")):
            self.assertEqual(self.ns["newest_package_version"]("VNS.Harbor", self.project), "18.4.0.11")
            local.newest.assert_called_once_with("VNS.Harbor", "18.4.0", "net10.0")
            local.newest.return_value = ""
            with self.assertRaisesRegex(BadRequest, "no version of VNS.Harbor for Umbraco 18.4.0"):
                self.ns["newest_package_version"]("VNS.Harbor", self.project)

    def test_older_pages_unlisted_and_other_frameworks(self):
        pages = {self.INDEX: {"items": [{"items": [entry("1.2.0", "netstandard2.0"), entry("1.10.0", ".NETFramework4.8")]},
                                        {"items": [entry("2.0.0", "net11.0"), entry("1.11.0", "net10.0", listed=False)]}]}}
        with self.answer(pages):
            self.assertEqual(self.ns["newest_package_version"]("Umbraco.Forms", self.project), "1.2.0")
        pages = {self.INDEX: {"items": [{"items": [entry("3.0.0")]}]}}
        with self.answer(pages):
            self.assertEqual(self.ns["newest_package_version"]("Umbraco.Forms", self.project), "3.0.0")

    def test_none_that_fits_says_so(self):
        pages = {self.INDEX: {"items": [{"items": [entry("19.0.0", "net11.0")]}]}}
        with self.answer(pages), self.assertRaisesRegex(BadRequest, "net10.0.*19.0.0"):
            self.ns["newest_package_version"]("Umbraco.Forms", self.project)

    def test_none_found_asks_for_a_version(self):
        with self.answer({self.INDEX: {"items": []}}), self.assertRaisesRegex(BadRequest, "Give the version"):
            self.ns["newest_package_version"]("Umbraco.Forms")
        with mock.patch.object(urllib.request, "urlopen", side_effect=OSError("offline")), self.assertRaises(BadRequest):
            self.ns["newest_package_version"]("VNS.Harbor")

    def test_frameworks(self):
        fits = self.ns["framework_fits"]
        self.assertTrue(fits("net10.0", "net8.0"))
        self.assertTrue(fits("net10.0", "net10.0"))
        self.assertTrue(fits("net10.0", ".NETStandard2.0"))
        self.assertFalse(fits("net10.0", "net11.0"))
        self.assertFalse(fits("net10.0", "net48"))
        self.assertTrue(fits("", "net11.0"))

    def test_the_add_names_the_version(self):
        self.assertIn("version = version or newest_package_version(package, projects[0])", self.source)


class DefaultUmbracoTests(unittest.TestCase):
    """A new Umbraco site is offered the newest Umbraco of the major version harbor site create is made for"""

    def setUp(self):
        import threading
        import time
        tree = ast.parse(APP.read_text())
        wanted = ("umbraco_version_key", "newest_umbraco_of", "ask_newest_umbraco", "default_umbraco_version")
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        version = next(node for node in tree.body if isinstance(node, ast.Assign)
                       and any(getattr(target, "id", "") == "VERSION_RE" for target in node.targets))
        self.started = []
        thread = mock.Mock(side_effect=lambda target, daemon: self.started.append(target) or mock.Mock())
        self.ns = {"urllib": urllib, "json": json, "re": re, "os": __import__("os"), "time": time, "app": mock.Mock(),
                   "threading": mock.Mock(Thread=thread), "NEWEST_UMBRACO": {"versions": [], "checked": 0.0, "asking": False},
                   "NEWEST_UMBRACO_LOCK": threading.Lock(), "HARBOR_DIR": "/harbor",
                   "read_text": lambda path: 'DEFAULT_UMBRACO_VERSION = "18.3.1"\n'}
        exec(compile(ast.Module(body=[version, *nodes], type_ignores=[]), "app", "exec"), self.ns)

    def answer(self, versions):
        return mock.patch.object(urllib.request, "urlopen", return_value=mock.MagicMock(
            __enter__=lambda self: io.BytesIO(json.dumps({"versions": versions}).encode())))

    def test_the_newest_of_the_same_major_once_nuget_has_answered(self):
        # The first ask does not wait for nuget.org
        self.assertEqual(self.ns["default_umbraco_version"](), "18.3.1")
        self.assertEqual(len(self.started), 1)
        with self.answer(["17.9.0", "18.3.1", "18.3.2", "18.10.0-rc1", "19.0.0"]):
            self.started[0]()
        self.assertEqual(self.ns["default_umbraco_version"](), "18.3.2")
        # Kept an hour: not asked again
        self.assertEqual(len(self.started), 1)

    def test_nuget_out_of_reach_gives_the_known_version(self):
        self.ns["default_umbraco_version"]()
        with mock.patch.object(urllib.request, "urlopen", side_effect=OSError("offline")):
            self.started[0]()
        self.assertEqual(self.ns["default_umbraco_version"](), "18.3.1")
        self.assertFalse(self.ns["NEWEST_UMBRACO"]["asking"])


if __name__ == "__main__":
    unittest.main()
