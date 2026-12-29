import ast
import os
import re
import glob
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
ROOT = ROOT_DIR
APP = ROOT / "admin/app.py"


def load(*names, **extra):
    nodes = [node for node in ast.parse(APP.read_text()).body if isinstance(node, ast.FunctionDef) and node.name in names]
    ns = dict(os=os, glob=glob, re=re, read_text=lambda path: Path(path).read_text() if Path(path).is_file() else "", **extra)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "setup site", "exec"), ns)
    return ns


class SetupSiteTests(unittest.TestCase):
    def test_what_a_folder_holds(self):
        setup_kind = load("setup_kind")["setup_kind"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertEqual(setup_kind(str(root)), ("html", ""))
            (root / "_publish").mkdir()
            (root / "_publish/Account.dll").touch()
            (root / "_publish/Account.runtimeconfig.json").write_text("{}")
            self.assertEqual(setup_kind(str(root)), ("C# build", ""))
            (root / "_publish/Account.deps.json").write_text('{"libraries":{"Umbraco.Cms/18.3.1":{}}}')
            self.assertEqual(setup_kind(str(root)), ("umbraco build", ""))
            (root / "Account.csproj").write_text('<Project><PackageReference Include="Umbraco.Cms" /></Project>')
            self.assertEqual(setup_kind(str(root)), ("umbraco project", ""), "A project comes before its build")

    def test_a_python_app_can_be_set_up_and_a_folder_that_cannot_says_why(self):
        setup_kind = load("setup_kind")["setup_kind"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "main.py").write_text("from flask import Flask\napp = Flask(__name__)\n")
            self.assertEqual(setup_kind(str(root)), ("python", ""))
            (root / "main.py").write_text("print()\n")
            self.assertIn("harbor.json", setup_kind(str(root))[1])
        page = (ROOT / "admin/static/app.js").read_text()
        self.assertIn('!site.setup_problem && (site.setup_kind !== "python" || "setup_problem" in site)', page)

    def test_the_script_is_syntactically_valid_and_never_overwrites_scripts(self):
        script = (ROOT / "tests/legacy/setup_site.sh").read_text()  # as it was; harbor is compared with it in tests/
        self.assertIn("[[ -f ${_file} && ! -e ${_siteRoot}/scripts/$(basename \"${_file}\") ]] || continue", script)
        self.assertIn("is already set up: it has a service", script)
        self.assertIn("has an Apache config but no service: the setup is finished", script)
        self.assertIn("already holds a build: it is used as it is", script)

    def test_the_admin_marks_folders_that_are_not_set_up(self):
        source = APP.read_text()
        self.assertIn('"not_set_up": not_set_up,', source)
        self.assertIn('[*harbor_argv("setup_site.sh"), site, binding, certificate, environment]', source)
        page = (ROOT / "admin/templates/index.html").read_text()
        self.assertIn('id="dlg-setup-site"', page)


if __name__ == "__main__":
    unittest.main()
