"""A migrated site (phase 6): the admin runs the harbor command each system script called, and the site's own scripts
from Harbor's folder, as it ran the scripts in the site folder before"""
import ast
import json
import os
from pathlib import Path
import re
import tempfile
import unittest

from flask import abort
from werkzeug.exceptions import BadRequest

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin"
NAMES = ("HARBOR_SCRIPTS", "HARBOR_TARGET_SCRIPTS", "site_migrated", "migrated_site_json", "custom_scripts_dir", "own_scripts_dir", "migrated_scripts",
         "target_scripts", "harbor_script_command", "publish_entry")


class MigratedScriptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        tree = ast.parse((APP / "app.py").read_text())
        nodes = [node for node in tree.body if (isinstance(node, ast.FunctionDef) and node.name in NAMES)
                 or (isinstance(node, ast.Assign) and any(getattr(target, "id", "") in NAMES for target in node.targets))]
        self.ns = {"os": os, "json": json, "re": re, "abort": abort, "HARBOR_COMMAND": "/vns/bin/harbor",
                   "HARBOR_SITES": str(self.root / "state"), "WEB_ROOT": str(self.root / "www"),
                   "SCRIPT_RE": re.compile(r"^[A-Za-z0-9_.-]+\.sh$"), "TARGET_SCRIPTS": ("publish_prod.sh", "sync_prod.sh", "clear_logs_prod.sh"),
                   "target_folder": lambda root, target: os.path.join(root, "scripts", "targets", target),
                   "target_scope": lambda target: "prod" if target == "prod" else "target-" + target,
                   # A script the admin runs is root's: here the tests' own user makes them
                   "runnable": lambda path: path}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "migrated scripts", "exec"), self.ns)
        state = self.root / "state/shop.dk"
        state.mkdir(parents=True)
        (state / "migrated.json").write_text("{}")
        (state / "site.json").write_text(json.dumps({"scripts": ["publish_local.sh", "change_env.sh", "edit_conf.sh"],
                                                     "targets": {"test": ["publish_prod.sh", "clear_logs_prod.sh"]}}))
        (self.root / "www/shop.dk/scripts").mkdir(parents=True)
        (self.root / "www/shop.dk/scripts/hello_world.sh").write_text("echo hello\n")

    def test_each_script_is_its_harbor_command(self):
        command = self.ns["harbor_script_command"]
        harbor = ["/usr/bin/python3", "/vns/bin/harbor"]
        self.assertEqual(command("shop.dk", "publish_local.sh"), harbor + ["site", "publish", "shop.dk"])
        self.assertEqual(command("shop.dk", "change_env.sh"), harbor + ["site", "action", "shop.dk", "change_env"])
        self.assertEqual(command("shop.dk", "restart_apache.sh"), harbor + ["server", "restart-apache"])
        self.assertEqual(command("shop.dk", "sync_prod.sh", "test"), ["/usr/bin/env", "VNS_TARGET=test", *harbor, "env", "sync", "shop.dk", "main", "test"])
        self.assertEqual(command("shop.dk", "publish_prod.sh", "test"), ["/usr/bin/env", "VNS_TARGET=test", *harbor, "env", "publish", "shop.dk"])
        self.assertEqual(command("shop.dk", "hello_world.sh"), ["/bin/bash", str((self.root / "www/shop.dk/scripts/hello_world.sh").resolve())])
        for name in ("nothing.sh", "../migrated.json"):
            with self.assertRaises(BadRequest):
                command("shop.dk", name)

    def test_what_it_shows(self):
        self.assertEqual(self.ns["migrated_scripts"]("shop.dk"), ["change_env.sh", "edit_conf.sh", "hello_world.sh", "publish_local.sh"])
        self.assertEqual(self.ns["target_scripts"]("shop.dk", "test"), ["publish_prod.sh", "clear_logs_prod.sh"])
        # One added after the migration: what an environment of its kind gets
        self.assertEqual(self.ns["target_scripts"]("shop.dk", "staging", "umbraco"), ["publish_prod.sh", "sync_prod.sh", "clear_logs_prod.sh"])
        self.assertEqual(self.ns["target_scripts"]("shop.dk", "staging", "csharp"), ["publish_prod.sh"])
        self.assertEqual(self.ns["publish_entry"]("shop.dk"), "harbor:test")
        self.assertEqual(self.ns["publish_entry"]("shop.dk", "test"), "harbor:target-test")


if __name__ == "__main__":
    unittest.main()


class ProjectScriptsTests(unittest.TestCase):
    def test_a_copied_build_that_has_its_project_now_can_be_published(self):
        """A copy of a site that was a build from a machine recorded no scripts; with its project now it gets a C# site's
        tools (cp-444 had no Publish, and harbor-ai's publish said Unknown script)"""
        import ast
        tree = ast.parse((APP / "app.py").read_text())
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "project_scripts"
                 or isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("PROJECT_SCRIPTS", "MIGRATED_PROJECT_SCRIPTS")]
        names = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "app", "exec"), names)
        given = names["project_scripts"]([], True, True, "umbraco")
        self.assertIn("publish.sh", given)
        self.assertIn("clear_logs.sh", given)
        self.assertNotIn("clear_logs.sh", names["project_scripts"]([], True, True, "csharp"))
        # What it recorded stays as it is; a build without a project keeps none of a project's tools
        self.assertEqual(names["project_scripts"](["edit_conf.sh", "publish.sh"], True, True, "csharp"), ["edit_conf.sh", "publish.sh"])
        self.assertEqual(names["project_scripts"](["edit_conf.sh", "publish.sh"], False, True, "csharp"), ["edit_conf.sh"])
        # An Umbraco build without a project has its logs to clear, as one with a project has
        self.assertEqual(names["project_scripts"]([], False, True, "umbraco"), ["clear_logs.sh"])
        self.assertEqual(names["project_scripts"](["clear_logs.sh", "publish.sh"], False, True, "umbraco"), ["clear_logs.sh"])
        self.assertEqual(names["project_scripts"]([], False, True, "html"), [])
        # Also one not recorded as migrated, as a build put here is not (444 on linux-01 still had no Clear logs)
        self.assertEqual(names["project_scripts"]([], False, False, "umbraco"), ["clear_logs.sh"])
        # A site with its scripts in its folder (not migrated) is left as it is
        self.assertEqual(names["project_scripts"]([], True, False, "csharp"), [])

    def test_clear_logs_runs_on_a_build_not_recorded_as_migrated(self):
        """The button alone is not enough: without a script in its folder the task said Unknown script"""
        import ast
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "444.dk/scripts").mkdir(parents=True)
            source = (APP / "app.py").read_text()
            nodes = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == "harbor_clears_logs"]
            names = {"os": os, "WEB_ROOT": root, "own_scripts_dir": lambda site: os.path.join(root, "state", site)}
            exec(compile(ast.Module(body=nodes, type_ignores=[]), "app", "exec"), names)
            self.assertTrue(names["harbor_clears_logs"]("444.dk", "clear_logs.sh"))
            self.assertFalse(names["harbor_clears_logs"]("444.dk", "publish.sh"))
            # One with a script of its own runs that
            (Path(root) / "444.dk/scripts/clear_logs.sh").write_text("# own")
            self.assertFalse(names["harbor_clears_logs"]("444.dk", "clear_logs.sh"))
            self.assertIn('site_migrated(site_arg(data)) or harbor_clears_logs(site_arg(data), data.get("script"))', source)
