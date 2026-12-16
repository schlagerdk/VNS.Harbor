"""A user's shell holds only the folders they have Terminal on: an environment alone, without the main site's (1.0.82)"""
import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from flask import Flask, abort

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "lib"))
import access  # noqa: E402

APP = ROOT_DIR / "admin" / "app.py"


class UserShellTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.web = os.path.realpath(folder.name)
        self.site = os.path.join(self.web, "shop.dk")
        for name in ("_production", "_staging", "scripts"):
            os.makedirs(os.path.join(self.site, name))
        environments = {"prod": os.path.join(self.site, "_production"), "staging": os.path.join(self.site, "_staging")}
        self.user = {"id": "u_1", "role": "user", "web": True, "sites": {"shop.dk": {"envs": ["prod"], "actions": ["terminal"]}}}
        self.ns = dict(os=os, abort=abort, access=access, WEB_ROOT=self.web, SHELL_ETC=("passwd",), SHELL_HIDDEN=("/srv",),
                       me=lambda: self.user, linux_names=lambda: {"u_1": "anna"}, linux_users_changed=lambda: None, shell_profile=lambda: None,
                       target_ids=lambda root: list(environments) if root == self.site else [],
                       parse_prod=lambda root, target: {"PROD_LOCAL_PATH": environments[target], "PROD_TARGET": ""})
        nodes = [node for node in ast.parse(APP.read_text()).body
                 if isinstance(node, ast.FunctionDef) and node.name in ("local_environment_folders", "shell_folders", "user_shell")]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), self.ns)
        self.app = Flask(__name__)

    def shell(self, cwd):
        with self.app.test_request_context():
            return self.ns["user_shell"]("shop.dk", cwd)

    def test_an_environment_alone(self):
        argv = self.shell(os.path.join(self.site, "_production"))
        self.assertIn("BindPaths=" + os.path.join(self.site, "_production"), argv)
        self.assertNotIn("BindPaths=" + self.site, argv, "the main site's folder is not in the shell")
        self.assertFalse(any(item.endswith("_staging") for item in argv))
        # The main site's folder and the other environment's cannot be started in
        for folder in (self.site, os.path.join(self.site, "_staging")):
            with self.assertRaises(Exception) as caught:
                self.shell(folder)
            self.assertEqual(getattr(caught.exception, "code", None), 403, folder)

    def test_what_is_not_theirs_says_no_access(self):
        """A user typing reboot got Ubuntu's command-not-found and its apt warnings: their shell is marked (HARBOR_SHELL),
        and Harbor's profile says No access to an administrator's command, sudo, su and systemctl's changes (1.0.294)"""
        argv = self.shell(os.path.join(self.site, "_production"))
        self.assertIn("HARBOR_SHELL=1", argv)
        # bash 4 or later, as the servers have (a Mac's own bash is 3.2, without command_not_found_handle)
        bash = next((found for found in (shutil.which("bash", path="/opt/homebrew/bin:/usr/local/bin"), shutil.which("bash"))
                     if found and subprocess.run([found, "-c", "[ ${BASH_VERSINFO[0]} -ge 4 ]"]).returncode == 0), None)
        if not bash:
            self.skipTest("no bash 4 or later here")
        profile = ROOT_DIR / "templates/shell/harbor-shell.sh"

        def run(command, marked=True):
            env = {"PATH": "/usr/bin:/bin", **({"HARBOR_SHELL": "1"} if marked else {})}
            return subprocess.run([bash, "-c", f". {profile}; {command}"], capture_output=True, text=True, env=env)
        sbin = next((name for name in ("reboot", "shutdown", "halt") if any(os.access(f"{folder}/{name}", os.X_OK) for folder in ("/usr/sbin", "/sbin"))), None)
        if sbin:
            found = run(sbin)
            self.assertEqual((found.returncode, found.stderr), (126, f"{sbin}: No access\n"))
        for command, said in (("sudo reboot", "sudo: No access\n"), ("su -", "su: No access\n"), ("systemctl reboot", "systemctl reboot: No access\n"),
                              ("systemctl --no-pager restart shop.dk", "systemctl restart: No access\n"), ("nosuchcommand-x", "nosuchcommand-x: command not found\n")):
            self.assertEqual(run(command).stderr, said, command)
        # VNS.Harbor stays in an Umbraco site, also in a shell without the mark; anything else goes to dotnet as it was
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            fake = root / "dotnet"
            fake.write_text("#!/bin/sh\necho \"dotnet called: $*\"\n")
            fake.chmod(0o755)
            for name, text in (("shop", '<PackageReference Include="Umbraco.Cms" Version="18.4.0" />'), ("plain", "")):
                (root / name).mkdir()
                (root / name / "Shop.csproj").write_text(f"<Project>{text}</Project>")
            here = root / "harbor-shell.sh"
            here.write_text(profile.read_text().replace("/var/www/*.csproj", f"{root}/*.csproj"))

            def dotnet(where, command):
                return subprocess.run([bash, "-c", f". {here}; {command}"], capture_output=True, text=True, cwd=root / where, env={"PATH": f"{root}:/usr/bin:/bin:/opt/homebrew/bin"})
            for where, command in (("shop", "dotnet remove package vns.harbor"), ("shop", "dotnet remove Shop.csproj package VNS.Harbor"), ("shop", "dotnet package remove VNS.Harbor"),
                                   ("plain", "dotnet remove ../shop package VNS.Harbor"), ("plain", "dotnet package remove VNS.Harbor --project ../shop/Shop.csproj"),
                                   ("plain", "dotnet package remove VNS.Harbor --project=../shop/Shop.csproj")):
                found = dotnet(where, command)
                self.assertEqual((found.returncode, found.stdout), (1, ""), command)
                self.assertIn("part of Harbor", found.stderr)
            for where, command in (("shop", "dotnet remove package uSync"), ("plain", "dotnet remove package VNS.Harbor"), ("shop", "dotnet add package VNS.Harbor"), ("shop", "dotnet --info")):
                self.assertEqual(dotnet(where, command).stdout, f"dotnet called: {command[7:]}\n", command)
        # rm of the whole system, a folder right under it, the sites' folder or a site's own folder: No access. Never the
        # real rm here: a stand-in that only says it was called is first in PATH, so a broken check removes nothing
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder, "rm")
            fake.write_text("#!/bin/sh\necho \"rm called: $*\"\n")
            fake.chmod(0o755)

            def rm(command):
                env = {"PATH": f"{folder}:/usr/bin:/bin", "HARBOR_SHELL": "1"}
                return subprocess.run([bash, "-c", f". {profile}; {command}"], capture_output=True, text=True, env=env)
            for command in ("rm -rf /", "rm -rf --no-preserve-root /", "rm -rf /etc", "rm -r /var/www", "rm -rf /var/www/shop.dk",
                            "rm -rf /var/www/shop.dk/../"):
                found = rm(command)
                self.assertEqual((found.returncode, found.stderr, found.stdout), (126, "rm: No access\n", ""), command)
            # A file in a site still goes to rm
            self.assertEqual(rm("rm -f /var/www/shop.dk/old.txt").stdout, "rm called: -f /var/www/shop.dk/old.txt\n")
        # Every other shell (root's, an administrator's) is left as it is
        self.assertNotIn("No access", run("type sudo 2>&1; type su 2>&1", marked=False).stdout)

    def test_the_main_site_without_its_environments(self):
        self.user["sites"]["shop.dk"]["envs"] = ["main"]
        argv = self.shell(self.site)
        self.assertIn("BindPaths=" + self.site, argv)
        self.assertIn("InaccessiblePaths=-" + os.path.join(self.site, "_production"), argv)
        self.assertIn("InaccessiblePaths=-" + os.path.join(self.site, "_staging"), argv)
        with self.assertRaises(Exception):
            self.shell(os.path.join(self.site, "_staging"))
        with self.assertRaises(Exception):
            self.shell(os.path.join(self.site, "scripts"))

    def test_the_main_site_and_an_environment(self):
        self.user["sites"]["shop.dk"]["envs"] = ["main", "prod"]
        argv = self.shell(os.path.join(self.site, "_production"))
        self.assertIn("BindPaths=" + self.site, argv)
        self.assertNotIn("InaccessiblePaths=-" + os.path.join(self.site, "_production"), argv)
        self.assertIn("InaccessiblePaths=-" + os.path.join(self.site, "_staging"), argv)


if __name__ == "__main__":
    unittest.main()
