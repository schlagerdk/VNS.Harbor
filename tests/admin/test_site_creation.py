import ast
import glob
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from werkzeug.exceptions import HTTPException
from unittest.mock import Mock, patch

from flask import Flask, abort, jsonify
from werkzeug.exceptions import BadRequest

from lib.domain_names import display_dns_name, normalize_dns_name, normalize_site_name, service_name
from tests.admin.app_targets import add_target_helpers

ROOT_DIR = Path(__file__).resolve().parents[2]
APP = ROOT_DIR / "admin"
# create_site.sh as it was before it ran harbor: harbor site create is compared with it in tests/test_sites_create.py
CREATE = (ROOT_DIR / "tests/legacy/create_site.sh").read_text()


class UnicodeScriptTests(unittest.TestCase):
    def test_sql_startup_button_tasks_are_removed(self):
        self.ns.update(WEB_ROOT="/var/www", site_units=lambda site: ["æøå.test"])
        with self.assertRaises(BadRequest):
            self.ns["build_command"]({"kind": "unit_tool", "site": "æøå.test",
                                      "unit": "other.test", "tool": "configure_sql_startup"})

    def test_several_packages_are_added_in_one_task(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder, "shop.test/Shop.csproj")
            project.parent.mkdir()
            project.write_text("<Project></Project>")
            local = Mock(HARBOR_PACKAGE="VNS.Harbor", project_needs=lambda path: ("18.4.0", "net10.0"))
            self.ns.update(WEB_ROOT=folder, site_arg=lambda data: data["site"], site_info=lambda site, checks: {"kind": "umbraco"}, sys=sys, shlex=shlex, LIB_DIR="/lib",
                           _local_packages=local, newest_package_version=lambda name, path: "9.9.9", PACKAGE_RE=re.compile(r"[A-Za-z0-9._-]+"), VERSION_RE=re.compile(r"[0-9][0-9A-Za-z.+-]*"))
            build = lambda **data: self.ns["build_command"]({"kind": "dotnet_package", "site": "shop.test", **data})
            title, argv, _ = build(action="add", packages=["Shop.A", "Shop.B"], versions=["1.0.0", ""])
            self.assertEqual(title, "Add NuGet packages: Shop.A, Shop.B (shop.test)")
            self.assertIn(f"set {project} Shop.A 1.0.0 && ", argv[2])
            self.assertIn(f"set {project} Shop.B 9.9.9 && ", argv[2])
            self.assertEqual(argv[2].count("dotnet restore"), 1)
            # One alone, as Multi action sends it
            self.assertIn("Shop.A 2.0.0 && ", build(action="add", package="Shop.A", version="2.0.0")[1][2])
            for wrong in ({"versions": ["1.0.0"]}, {"versions": ["1.0.0", "; reboot"]}):
                with self.assertRaises(BadRequest):
                    build(action="add", packages=["Shop.A", "Shop.B"], **wrong)
            # Harbor's own stays in an Umbraco site, and can go from another
            with self.assertRaises(BadRequest):
                build(action="remove", packages=["Shop.A", "vns.harbor"])
            local.project_needs = lambda path: ("", "net10.0")
            self.assertIn("remove", build(action="remove", packages=["vns.harbor"])[1][2])

    def test_remote_sql_startup_task_is_removed(self):
        self.ns.update(WEB_ROOT="/var/www", remote_site=Mock(), REMOTE_STATUS={})
        with self.assertRaises(BadRequest):
            self.ns["build_command"]({
                "kind": "remote_tool", "site": "example.test", "tool": "configure_sql_startup"})
    def test_acme_redirect_exclusions_escape_literal_dot(self):
        templates = [
            ROOT_DIR / "templates" / kind / "apache.conf.tpl"
            for kind in ("sites/python", "admin", "sites/csharp", "sites/csharp/umbraco")
        ]
        for template in templates:
            with self.subTest(template=template):
                self.assertIn(r"RewriteCond %{REQUEST_URI} !^/\.well-known/acme-challenge/",
                              template.read_text())
        for path in (ROOT_DIR / "lib/common.sh",
                     ROOT_DIR / "tests/legacy/solutionfiles/csharp/prod-scripts/publish_prod.sh"):
            self.assertNotIn("!^/.well-known/acme-challenge/", path.read_text())
        source = (ROOT_DIR / "lib/common.sh").read_text()
        line = next(line.strip() for line in source.splitlines()
                    if "printf '<VirtualHost *:80>" in line)
        result = subprocess.run(
            ["bash", "-c", '_binding=example.test; ' + line],
            capture_output=True, text=True, check=True)
        self.assertIn(r"RewriteCond %{REQUEST_URI} !^/\.well-known/acme-challenge/",
                      result.stdout)

    def setUp(self):
        nodes = [
            node for node in ast.parse((APP / "app.py").read_text()).body
            if (isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == "SCRIPT_RE"
                        for target in node.targets))
            or (isinstance(node, ast.FunctionDef) and node.name == "build_command")
        ]
        self.ns = dict(re=re, os=os, NO_WEB="/nonexistent/no-web", glob=glob, sys=sys, abort=abort,
                       site_arg=lambda data: data["site"], service_name=service_name, HARBOR_DIR=str(ROOT_DIR), LIB_DIR=str(ROOT_DIR / "lib"),
                       # Run as root, a script must be root's: here the tests' own user makes them
                       own_scripts_dir=lambda site: "/nonexistent/" + site, runnable=lambda path: path)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "script validation", "exec"), self.ns)
        add_target_helpers(self.ns)

    def test_a_script_that_is_not_root_only_is_not_run(self):
        """The site's app user owns a folder that runs from its own folder, and could swap in a scripts folder"""
        from types import SimpleNamespace
        from unittest import mock
        nodes = [node for node in ast.parse((APP / "app.py").read_text()).body
                 if isinstance(node, ast.FunctionDef) and node.name in ("root_only", "runnable")]
        ns = dict(os=os, abort=abort)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "root only", "exec"), ns)
        for uid, mode, ok in ((0, 0o755, True), (33, 0o755, False), (0, 0o775, False), (0, 0o757, False)):
            with self.subTest(uid=uid, mode=oct(mode)), mock.patch("os.stat", return_value=SimpleNamespace(st_uid=uid, st_mode=mode)):
                self.assertEqual(ns["root_only"]("/var/www/site/scripts/run.sh"), ok)
        with mock.patch("os.stat", return_value=SimpleNamespace(st_uid=33, st_mode=0o755)):
            with self.assertRaises(Exception) as refused:
                ns["runnable"]("/var/www/site/scripts/run.sh")
            self.assertIn("is not run", str(refused.exception))
    def test_unicode_script_is_listed_and_can_be_run(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "example.test" / "scripts"
            folder.mkdir(parents=True)
            filename = "publish_tømrerentreprisen.sh"
            (folder / filename).write_text("#!/bin/bash\n")
            scripts = sorted(f for f in os.listdir(folder)
                             if self.ns["SCRIPT_RE"].match(f) and (folder / f).is_file())
            self.assertEqual(scripts, [filename])
            self.ns["WEB_ROOT"] = directory
            _, argv, cwd = self.ns["build_command"](
                {"kind": "script", "site": "example.test", "script": filename})
            self.assertEqual(argv, ["/bin/bash", str((folder / filename).resolve())])
            self.assertEqual(cwd, str(folder))

    def test_script_filter_retains_filename_restrictions(self):
        pattern = self.ns["SCRIPT_RE"]
        for name in ("publish.sh", "publish_æøå.sh", "SCRIPT-ÆØÅ.sh"):
            self.assertIsNotNone(pattern.match(name), name)
        for name in ("../publish.sh", "folder/publish.sh", "publish.sh\n",
                     "publish script.sh", "publish;touch.sh", "publish.txt"):
            self.assertIsNone(pattern.match(name), name)


class DotnetTemplateTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.runner = Mock()
        self.ns = dict(app=self.app, re=re, os=os, NO_WEB="/nonexistent/no-web", jsonify=jsonify,
                       subprocess=Mock(run=self.runner, SubprocessError=subprocess.SubprocessError),
                       dotnet_root_dir=lambda: "/usr/share/dotnet",
                       error=lambda message, status: (jsonify(error=message), status))
        nodes = [node for node in ast.parse((APP / "app.py").read_text()).body
                 if isinstance(node, ast.FunctionDef) and node.name in (
                     "parse_dotnet_templates", "api_dotnet_templates", "dotnet_template_output",
                     "installed_dotnet_templates", "parse_template_packages", "installed_template_packages")]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "dotnet templates", "exec"), self.ns)
        add_target_helpers(self.ns)
        columns = (42, 20, 18, 30)
        rows = [
            ("Template Name", "Short Name", "Language", "Tags"),
            tuple("-" * width for width in columns),
            ("ASP.NET Core Empty", "web", "[C#],F#", "Web/Empty"),
            ("ASP.NET Core Web API", "webapi", "[C#],F#", "Web/WebAPI"),
            ("Console App", "console", "[C#],F#,VB", "Common/Console"),
            ("Custom Template", "custom,alias", "C#", "Web/Custom"),
            ("dotnet gitignore file", "gitignore,.gitignore", "", "Config"),
            ("Razor Class Library", "razorclasslib", "C#", "Web/Razor/Library"),
            ("Worker Service", "worker", "C#", "Common/Worker/Web"),
            ("Test Project", "mstest", "C#", "Test/Desktop/Web"),
            ("Umbraco Extension", "umbraco-extension", "C#", "Web/CMS/Extension/Plugin"),
            ("Blazor Standalone", "blazorwasm", "C#", "Web/Blazor/WebAssembly"),
            ("Blazor Web App", "blazor", "C#", "Web/Blazor/WebAssembly"),
        ]
        self.output = "Installed templates:\n\n" + "\n".join(
            "  ".join(value.ljust(width) for value, width in zip(row, columns)).rstrip() for row in rows) + "\n"

    def test_lists_installed_templates_and_aliases(self):
        package_output = """Currently installed items:
   Custom.Templates
      Version: 2.0.0
      Templates:
         Custom Template (custom,alias) C#
      Uninstall Command:
         dotnet new uninstall Custom.Templates
"""
        self.runner.side_effect = [Mock(returncode=0, stdout=self.output), Mock(returncode=0, stdout=package_output)]
        response = self.app.test_client().get("/api/dotnet/templates")
        self.assertEqual(response.status_code, 200)
        templates = response.json["templates"]
        self.assertEqual([item["short_name"] for item in templates],
                         ["alias", "blazor", "custom", "web", "webapi"])
        self.assertEqual(next(item for item in templates if item["short_name"] == "web"),
                         dict(name="ASP.NET Core Empty", short_name="web",
                                            language="[C#],F#", tags="Web/Empty"))
        custom = next(item for item in templates if item["short_name"] == "custom")
        self.assertEqual(custom["package"], "Custom.Templates")
        self.assertEqual(custom["installed_version"], "2.0.0")
        args, kwargs = self.runner.call_args_list[0]
        self.assertEqual(args[0], ["dotnet", "new", "list", "--type", "project", "--language", "C#", "--tag", "Web"])
        self.assertEqual(kwargs["env"]["HOME"], "/root")
        self.assertEqual(kwargs["env"]["DOTNET_ROOT"], "/usr/share/dotnet")
        self.assertEqual(kwargs["env"]["DOTNET_CLI_UI_LANGUAGE"], "en-US")
        self.assertEqual(kwargs["timeout"], 60)
        self.assertEqual(self.runner.call_args_list[1].args[0], ["dotnet", "new", "uninstall"])

    def test_short_names_sort_alphabetically_ignoring_case(self):
        output = self.output.replace("custom,alias", "Zulu,Alpha  ").replace("console", "beta   ")
        templates = self.ns["parse_dotnet_templates"](output)
        self.assertEqual([item["short_name"] for item in templates],
                         [".gitignore", "Alpha", "beta", "blazor", "blazorwasm", "gitignore", "mstest",
                          "razorclasslib", "umbraco-extension", "web", "webapi", "worker", "Zulu"])

    def test_failures_are_reported_instead_of_empty_success(self):
        for result in (Mock(returncode=1, stdout="", stderr="SDK missing"),
                       Mock(returncode=0, stdout="Unexpected output")):
            self.runner.return_value = result
            response = self.app.test_client().get("/api/dotnet/templates")
            self.assertEqual(response.status_code, 502)
            self.assertIn("error", response.json)
        for exc in (FileNotFoundError("dotnet"), subprocess.TimeoutExpired("dotnet", 60)):
            self.runner.side_effect = exc
            self.assertEqual(self.app.test_client().get("/api/dotnet/templates").status_code, 502)

    def test_invalid_names_and_empty_tables_are_rejected(self):
        parser = self.ns["parse_dotnet_templates"]
        with self.assertRaises(ValueError):
            parser(self.output.replace("custom,alias", "../bad"))
        with self.assertRaises(ValueError):
            parser("\n".join(self.output.splitlines()[:4]))

    def test_template_package_parser_rejects_ambiguous_ownership(self):
        parser = self.ns["parse_template_packages"]
        output = """Currently installed items:
   One.Templates
      Version: 1.0.0
      Templates:
         Project (custom) C#
      Uninstall Command:
         dotnet new uninstall One.Templates

   Two.Templates
      Version: 2.0.0
      Templates:
         Project (custom) C#
"""
        with self.assertRaisesRegex(ValueError, "Multiple installed packages"):
            parser(output)


def shell_function(name):
    return re.search(r"^" + name + r"\(\) \{.*?^\}", CREATE, re.M | re.S).group()


class CreateCommandTests(unittest.TestCase):
    def setUp(self):
        source = ast.parse((APP / "app.py").read_text())
        nodes = [node for node in source.body if
                 isinstance(node, ast.FunctionDef) and node.name in ("build_command", "dns_name", "any_name_site") or
                 isinstance(node, ast.Assign) and any(
                     isinstance(target, ast.Name) and target.id in
                     ("NAME_RE", "BINDING_RE", "PROJECT_RE", "FOLDER_RE", "VERSION_RE", "PACKAGE_RE")
                     for target in node.targets)]
        self.ns = {"re": re, "os": os, "NO_WEB": "/nonexistent/no-web", "abort": abort, "HARBOR_DIR": str(ROOT_DIR), "LIB_DIR": str(ROOT_DIR / "lib"),
                   "site_dirs": lambda: [], "_normalize_dns_name": normalize_dns_name,
                   "_normalize_site_name": normalize_site_name, "service_name": service_name,
                   "installed_template_packages": lambda: {"custom": {"package": "Custom.Templates"}},
                   "installed_dotnet_templates": lambda: [{"short_name": name} for name in ("web", "webapi", "custom")],
                   "app": Flask(__name__), "subprocess": subprocess, "default_site_name": lambda: "",
                   "display_dns_name": lambda value: value}
        self.user = {"id": "root", "role": "admin"}
        self.ns["me"] = lambda: self.user
        self.ns["access"] = type("access", (), {"is_admin": staticmethod(lambda user: user["role"] == "admin")})
        self.here = {"example.test"}
        self.ns["points_here"] = lambda name: name in self.here
        self.ns["default_umbraco_version"] = lambda: "18.3.1"
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "create command", "exec"), self.ns)
        add_target_helpers(self.ns)
        self.data = dict(kind="create_site", site="example.test", binding="example.test",
                         type="csharp", csharp="empty", certificate="n")

    def command(self, **changes):
        argv = self.ns["build_command"](self.data | changes)[1]
        # harbor site create: its first four words stand for create_site.sh's two, so the positions below are as they were
        self.assertEqual(argv[:4], ["/usr/bin/python3", "/vns/bin/harbor", "site", "create"])
        return ["harbor", "site create", *argv[4:]]

    def test_https_needs_a_binding_that_points_here(self):
        self.assertEqual(self.command(certificate="y")[10], "y")
        self.here.clear()
        with self.assertRaises(HTTPException) as raised:
            self.command(certificate="y")
        self.assertEqual(raised.exception.code, 400)
        self.assertIn("does not point to this server", raised.exception.description)
        # HTTP is always possible, and the site for any name is left to the server
        self.assertEqual(self.command(certificate="n")[10], "n")
        self.assertEqual(self.command(certificate="y", binding="")[7], "*")

    def test_custom_template_is_a_separate_argument(self):
        args = self.command(template="webapi", version="18.3.1")
        self.assertEqual(args[2:], ["example.test", "csharp", "empty", "",
                                   "example.test", "example.test", "_development", "Debug", "n", "webapi", "Development"])

    def test_blank_template_preserves_default(self):
        self.assertEqual(self.command(template="  ")[-2], "")

    def test_blank_publish_folder_means_site_root(self):
        for value in ("", " ", "."):
            self.assertEqual(self.command(publish=value)[8], ".")
        # A new site is published to _development unless another folder is given
        self.assertEqual(self.command()[8], "_development")
        with self.assertRaises(BadRequest):
            self.command(publish="../other")

    def test_copy_command_is_allowlisted_and_takes_a_site_with_environments(self):
        self.ns.update(site_arg=lambda data: "source.test", ADMIN_SITE="admin.test", WEB_ROOT="/var/www")
        payload = {"kind": "copy_site", "site": "source.test", "target": "æøå.test", "binding": "æøå.example.test"}
        expected = ["/vns/bin/harbor", "site", "copy", "source.test", "æøå.test", "xn--5cab8c.example.test"]
        with patch.object(os.path, "isfile", return_value=False):
            self.assertEqual(self.ns["build_command"](payload)[1][1:], expected)
        # The copy is a site of its own: its environments stay with the source
        with patch.object(os.path, "isfile", return_value=True):
            self.assertEqual(self.ns["build_command"](payload)[1][1:], expected)
        self.ns.update(site_arg=lambda data: "admin.test")
        with self.assertRaisesRegex(BadRequest, "admin site"):
            self.ns["build_command"](payload)

    def test_unified_template_defaults_to_web_and_detects_umbraco(self):
        del self.data["csharp"]
        self.assertEqual(self.command(template="")[4:6], ["empty", ""])
        args = self.command(template="umbraco", version="13.16.4")
        self.assertEqual(args[4:6], ["umbraco", "13.16.4"])
        self.assertEqual(args[-2], "")
        self.assertEqual(self.command(template="umbraco", version=" ")[5], "18.3.1")
        args = self.command(template="custom", version="2.0.0")
        self.assertEqual(args[4:6], ["empty", "2.0.0"])
        self.assertEqual(args[-3:], ["custom", "Development", "Custom.Templates"])
        with self.assertRaisesRegex(BadRequest, "SDK templates"):
            self.command(template="web", version="2.0.0")
        with self.assertRaises(BadRequest):
            self.command(template="custom", version="--invalid")
        for changes in (dict(template=42), dict(template="custom", version=42)):
            with self.assertRaises(BadRequest):
                self.command(**changes)

    def test_umbraco_ignores_hidden_template(self):
        self.assertEqual(self.command(csharp="umbraco", version="13.3.2", template="bad name")[-2], "")

    def test_unknown_or_non_web_templates_are_rejected_before_launch(self):
        for legacy in (True, False):
            if not legacy:
                self.data.pop("csharp")
            for name in ("umbr", "console", "classlib", "missing"):
                with self.subTest(name=name, legacy=legacy), self.assertRaisesRegex(BadRequest, "exact short name"):
                    self.command(template=name)
            self.assertEqual(self.command(template="WEBAPI")[-2], "webapi")

    def test_environment_is_independent_of_build(self):
        for build in ("Debug", "Release"):
            for environment in ("Development", "Test", "Staging", "Production"):
                with self.subTest(build=build, environment=environment):
                    self.assertEqual(self.command(build=build, environment=environment)[-1], environment)
        self.assertEqual(self.command(build="Release")[-1], "Production")
        with self.assertRaises(BadRequest):
            self.command(environment="invalid")

    def test_invalid_templates_are_rejected(self):
        for value in ("--help", "../web", "web api", "web;echo", "web\napi"):
            with self.subTest(value=value), self.assertRaises(BadRequest):
                self.command(template=value)

    def test_html_command_is_unchanged(self):
        self.assertEqual(self.command(type="html")[-1], "n")

    def test_danish_names_are_converted_before_creating_every_site_type(self):
        for site_type in ("html", "python", "csharp"):
            with self.subTest(site_type=site_type):
                args = self.command(site="æøå.dk", binding="ÆØÅ.dk", type=site_type)
                self.assertEqual(args[2], "æøå.dk")
                self.assertEqual(args[7], "xn--5cab8c.dk")
                if site_type == "csharp":
                    self.assertEqual(args[6], "xn--5cab8c.dk")
        self.assertEqual(self.command(site="æøå.dk", project="æøå.dk")[6], "xn--5cab8c.dk")
        self.assertEqual(self.command(site="æøå.dk", project="Example")[6], "Example")

    def test_an_empty_binding_answers_any_name(self):
        self.assertEqual(self.command(binding="")[7], "*")
        self.assertEqual(self.command(binding="*")[7], "*")
        self.assertEqual(self.command(binding="sql-01")[7], "sql-01")
        self.assertEqual(self.command(binding="", certificate="y")[7], "*", "create_site.sh checks the server's name")
        with self.assertRaises(BadRequest):
            self.command(binding="sql-01", certificate="y")
        self.ns["default_site_name"] = lambda: "other.test"
        with self.assertRaisesRegex(BadRequest, "already answers any name"):
            self.command(binding="")
        # A user is asked for a binding, and never told of a site they do not know (1.0.77)
        self.user = {"id": "u_1", "role": "user", "create_sites": True}
        for binding in ("", "*"):
            with self.assertRaises(BadRequest) as refused:
                self.command(binding=binding)
            self.assertIn("Give the site a binding", refused.exception.description)
            self.assertNotIn("other.test", refused.exception.description)
        self.assertEqual(self.command(binding="example.test")[7], "example.test")

    def test_idn_duplicates_and_invalid_inputs_are_rejected(self):
        self.ns["site_dirs"] = lambda: ["xn--5cab8c.dk"]
        with self.assertRaisesRegex(BadRequest, "already exists"):
            self.command(site="æøå.dk")
        for field in ("site", "binding"):
            for value in (None, 42, "../æøå.dk", "https://æøå.dk", "æøå.dk\n",
                          "æ" * 60 + ".dk"):
                with self.subTest(field=field, value=value), self.assertRaises(BadRequest):
                    self.command(**{field: value})


class DomainNameTests(unittest.TestCase):
    def test_unicode_site_discovery_and_service_lookup(self):
        source = ast.parse((APP / "app.py").read_text())
        nodes = [node for node in source.body if
                 isinstance(node, ast.FunctionDef) and node.name in (
                     "site_dirs", "unit_of", "service_states", "service_port") or
                 isinstance(node, ast.Assign) and any(
                     isinstance(target, ast.Name) and target.id == "NAME_RE" for target in node.targets)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            name = "æøå.linux-01.vns.dk"
            (root / name).mkdir()
            (root / "services").mkdir()
            unit = service_name(name)
            (root / "services" / (unit + ".service")).write_text(
                "WorkingDirectory=/var/www/" + name + "\nExecStart=app --urls http://localhost:4100")
            runner = Mock(return_value=Mock(stdout="active\n"))
            ns = {"os": os, "re": re, "WEB_ROOT": directory, "service_name": service_name,
                  "SERVICE_DIR": str(root / "services"), "subprocess": Mock(run=runner),
                  "read_text": lambda path: Path(path).read_text()}
            exec(compile(ast.Module(body=nodes, type_ignores=[]), "unicode sites", "exec"), ns)
            add_target_helpers(ns)
            self.assertIn(name, ns["site_dirs"]())
            self.assertTrue(ns["unit_of"](name))
            self.assertEqual(ns["service_port"](name), "4100")
            self.assertEqual(ns["service_states"]([name]), {name: "active"})
            self.assertEqual(runner.call_args.args[0], ["systemctl", "is-active", unit + ".service"])

    def test_unicode_folders_are_not_converted_to_punycode(self):
        self.assertEqual(normalize_site_name("æøå.linux-01.vns.dk"), "æøå.linux-01.vns.dk")
        self.assertEqual(normalize_site_name("bla\u030abaer.dk"), "blåbaer.dk")
        self.assertEqual(service_name("æøå.linux-01.vns.dk"), "xn--5cab8c.linux-01.vns.dk")
        for name in ("../æøå", "a_b.dk", "a/b", "a;echo", "a\n", "a..dk"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                normalize_site_name(name)

    def test_display_names_preserve_unicode_and_ascii_labels(self):
        for value, expected in (("xn--5cab8c.linux-01.vns.dk", "æøå.linux-01.vns.dk"),
                                ("www.xn--blbr-roah.dk", "www.blåbær.dk"),
                                ("Example.test", "Example.test"), ("æøå.dk", "æøå.dk"), ("", "")):
            with self.subTest(value=value):
                self.assertEqual(display_dns_name(value), expected)
        with self.assertRaises(UnicodeError):
            display_dns_name("xn--.dk")

    def test_idn_canonicalization(self):
        for value, expected in (("æøå.dk", "xn--5cab8c.dk"),
                                ("ÆØÅ.dk", "xn--5cab8c.dk"),
                                ("blåbær.dk", "xn--blbr-roah.dk"),
                                ("bla\u030abaer.dk", "xn--blbaer-jua.dk"),
                                ("www.æøå.dk", "www.xn--5cab8c.dk"),
                                ("xn--5cab8c.dk", "xn--5cab8c.dk")):
            with self.subTest(value=value):
                self.assertEqual(normalize_dns_name(value, fully_qualified=True), expected)
        self.assertEqual(normalize_dns_name("Example.test"), "Example.test")
        self.assertEqual(normalize_dns_name("Example.test", fully_qualified=True), "example.test")
        self.assertEqual(normalize_dns_name("æøå"), "xn--5cab8c")

    def test_dns_limits_and_invalid_names(self):
        valid = ".".join(["a" * 63] * 3 + ["a" * 61])
        self.assertEqual(len(normalize_dns_name(valid)), 253)
        for value in ("", None, 42, "localhost", "a" * 64 + ".dk",
                      valid + "a", "æ" * 60 + ".dk", "-bad.dk", "bad-.dk",
                      "a..dk", "a.dk.", "*.æøå.dk", "æøå.dk/path", "æøå.dk:443",
                      "æøå.dk\n", "æ øå.dk", "a\x00.dk"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_dns_name(value, fully_qualified=True)

    def test_shell_normalization_matches_admin(self):
        for value, mode in (("æøå.dk", "binding"), ("blåbær.dk", "binding"),
                            ("æøå", "site"), ("Example.test", "site")):
            result = subprocess.run(
                ["bash", "-c", 'source "$1/lib/common.sh"; normalize_dns_name "$2" "$3"',
                 "test", str(ROOT_DIR), value, mode], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(),
                             normalize_dns_name(value, fully_qualified=True) if mode == "binding"
                             else normalize_site_name(value))


class CreateScriptTests(unittest.TestCase):
    def test_all_standard_html_pages_and_python_response_use_utf8(self):
        for template in (ROOT_DIR / "templates/sites").rglob("*.html"):
            with self.subTest(template=template):
                html = template.read_text(encoding="utf-8")
                self.assertIn('<meta charset="utf-8">', html[:1024])
                self.assertLess(html.index('<meta charset="utf-8">'), html.index("<title>"))
        source = (ROOT_DIR / "templates/sites/python/app/app.py").read_text()
        source = source.replace("@SITE@", "æøå.dk").replace("@PORT_HTTP@", "4100")
        ns = {"__name__": "test_standard_python_site"}
        exec(compile(source, "standard Python site", "exec"), ns)
        response = ns["app"].test_client().get("/")
        self.assertEqual(response.content_type, "text/html; charset=utf-8")
        self.assertEqual(response.data.decode("utf-8"), "Hello world from æøå.dk!")

    def test_html_site_declares_utf8_before_unicode_title(self):
        template = ROOT_DIR / "templates/sites/html/site/index.html"
        result = subprocess.run(
            ["bash", "-c", 'set -eu; source "$1/lib/common.sh"; _site=æøå.linux-01.vns.dk; '
             'set_site_vars; render "$2"', "test", str(ROOT_DIR), str(template)],
            capture_output=True, check=True)
        html = result.stdout.decode("utf-8")
        self.assertIn("Welcome to æøå.linux-01.vns.dk", html)
        self.assertLess(html.index('<meta charset="utf-8">'), html.index("<title>"))
        self.assertLess(html.index('<meta charset="utf-8">'), 1024)
        config = (ROOT_DIR / "templates/sites/html/apache.conf.tpl").read_text()
        self.assertIn("AddDefaultCharset UTF-8", config)

    def test_unicode_paths_and_ascii_service_are_rendered_together(self):
        with tempfile.TemporaryDirectory() as directory:
            template = Path(directory) / "fixture.tpl"
            template.write_text("@SITE@\n@SITE_ROOT@\n@SERVICE_NAME@\n")
            result = subprocess.run(
                ["bash", "-c", 'set -eu; source "$1/lib/common.sh"; _rootPath="$2"; '
                 '_site=æøå.dk; set_site_vars; mkdir -p "$_siteRoot"; '
                 'render "$3"; printf "service=%s\\n" "$_servicePath"',
                 "test", str(ROOT_DIR), directory, str(template)],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((Path(directory) / "æøå.dk").is_dir())
            self.assertIn(directory + "/æøå.dk", result.stdout)
            self.assertIn("service=/etc/systemd/system/xn--5cab8c.dk.service", result.stdout)
            self.assertNotIn("@SERVICE_NAME@", result.stdout)

    def test_cli_converts_names_before_setting_site_paths(self):
        prefix = CREATE.split("\nset_site_vars\n", 1)[0]
        prefix = re.sub(r"\$\{(\w+),,\}",
                        r"""$(printf '%s' "${\1}" | tr '[:upper:]' '[:lower:]')""", prefix)
        for site_type in ("html", "python", "csharp"):
            with self.subTest(site_type=site_type):
                result = subprocess.run(
                    ["bash", "-c", prefix + '\nprintf "site=%s binding=%s project=%s\\n" '
                     '"$_site" "$_binding" "$_projectName"', str(ROOT_DIR / "tests/legacy/create_site.sh"),
                     "æøå.dk", site_type, "empty", "", "", "ÆØÅ.dk", "", "", "n"],
                    cwd=ROOT_DIR / "tests/legacy", input="\n", capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("site=æøå.dk binding=xn--5cab8c.dk", result.stdout)
                if site_type == "csharp":
                    self.assertIn("project=xn--5cab8c.dk", result.stdout)

    def run_creation(self, kind="empty", version=None, template="", extra=""):
        if version is None:
            version = "18.3.1" if kind == "umbraco" else ""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "_publish").mkdir()
            script = """
set -euo pipefail
_site=example.test
_siteRoot=ROOT
_apacheDir=ROOT
_solutionFolder=/templates
_projectName=Example
_publishFolder=_publish
_publishArg=_publish
_buildConfig=Debug
_createCertificate=n
_templateProvided=y
_templatePackageArg=""
_dotNetVersion=net10.0
_defaultUmbracoVersion=18.3.1
_defaultUmbraco13Version=13.16.4
ask() { :; }
validate_publish_folder() { :; }
allocate_ports() { :; }
install_scripts() { :; }
exclude_from_build() { :; }
configure_project_dotnet() { echo "configure:$1"; }
install_apache_config() { :; }
install_service() { :; }
ensure_dotnet_channel() { echo "ensure:$1"; }
create_umbraco_project() { echo "umbraco:${_dotNetVersion}:${_umbracoVersion}"; }
sudo() {
    printf 'sudo:'
    printf ' <%s>' "$@"
    printf '\\n'
    if [[ $1 == tee ]]; then
        cat > "$2"
    elif [[ $1 == dotnet && $2 == new ]]; then
        touch "${_siteRoot}/${_projectName}.csproj"
    fi
}
""".replace("ROOT", shlex.quote(directory))
            script += "\n_csharpKind=" + shlex.quote(kind)
            script += "\n_umbracoVersion=" + shlex.quote(version)
            script += "\n_templateName=" + shlex.quote(template)
            script += "\n" + shell_function("create_csharp") + "\n" + extra + "\ncreate_csharp\n"
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            global_file = root / "global.json"
            sdk = json.loads(global_file.read_text()) if global_file.exists() else None
            return result, sdk

    def test_empty_defaults_to_web(self):
        result, sdk = self.run_creation()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("<dotnet> <new> <web> <--name> <Example> <--output> <.>", result.stdout)
        self.assertIsNone(sdk)

    def test_root_publish_reaches_creation_and_service(self):
        result, _ = self.run_creation(extra="""
_publishArg=.
install_service() { echo "destination:${_docRoot}"; }
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("<-p:PublishDir=.>", result.stdout)
        self.assertIn("/wwwroot", result.stdout)
        self.assertNotIn("/./", result.stdout)

    def test_rendered_root_publish_paths_have_no_dot_component(self):
        for folder in (".", "_publish"):
            for template in ("csharp/service.tpl", "csharp/umbraco/service.tpl",
                             "csharp/apache.conf.tpl", "csharp/umbraco/apache.conf.tpl"):
                with self.subTest(folder=folder, template=template):
                    result = subprocess.run(
                        ["bash", "-c",
                         'set -eu; source "$1/lib/common.sh"; _site=example.test; '
                         'set_site_vars; _publishFolder="$2"; _docRoot="$_siteRoot/wwwroot"; '
                         'if [[ "$2" != . ]]; then _docRoot="$_siteRoot/$2/wwwroot"; fi; '
                         'render "$1/templates/sites/$3"',
                         "test", str(ROOT_DIR), folder, template],
                        capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertNotIn("/./", result.stdout)
                    root = "/var/www/example.test" + ("/_publish" if folder != "." else "")
                    if template.endswith("service.tpl"):
                        self.assertIn("WorkingDirectory=" + root + "\n", result.stdout)
                        self.assertIn(root + "/example.test.dll", result.stdout)
                    else:
                        self.assertIn(root + "/wwwroot", result.stdout)

    def test_root_publish_is_not_excluded_from_project_build(self):
        result = subprocess.run(
            ["bash", "-c", 'source "$1/lib/common.sh"; validate_publish_folder .; exclude_from_build /missing.csproj .',
             "test", str(ROOT_DIR)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_custom_template_runs_in_site_folder(self):
        result, _ = self.run_creation(template="webapi",
                                      extra='exclude_from_build() { [[ $PWD == "$_siteRoot" ]]; }')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("<dotnet> <new> <webapi>", result.stdout)
        self.assertIn("<dotnet> <publish> <", result.stdout)
        self.assertIn("/Example.csproj> <-c>", result.stdout)
        self.assertIn("configure:", result.stdout)

    def test_invalid_template_fails_before_creating_site(self):
        result, _ = self.run_creation(template="--help")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid template name", result.stderr)
        self.assertNotIn("sudo:", result.stdout)

    def test_template_package_version_installs_before_project_creation(self):
        result, _ = self.run_creation(template="custom", version="2.0.0",
                                      extra='_templatePackageArg="Custom.Templates"')
        self.assertEqual(result.returncode, 0, result.stderr)
        install = "<dotnet> <new> <install> <Custom.Templates@2.0.0> <--force>"
        create = "<dotnet> <new> <custom> <--name>"
        self.assertLess(result.stdout.index(install), result.stdout.index(create))
        result, _ = self.run_creation(template="web", version="2.0.0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("NuGet template package", result.stderr)
        self.assertNotIn("sudo:", result.stdout)
    def test_umbraco13_uses_sdk_and_target_net8(self):
        for version in ("13", "13.3.2", "13.12.0"):
            with self.subTest(version=version):
                result, sdk = self.run_creation(kind="umbraco", version=version)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("ensure:8.0", result.stdout)
                self.assertIn("umbraco:net8.0:", result.stdout)
                self.assertEqual(sdk["sdk"]["version"], "8.0.100")
                self.assertEqual(sdk["sdk"]["rollForward"], "latestFeature")

    def test_unsupported_umbraco13_fails_explicitly(self):
        for version in ("13.0.0", "13.3.1", "13.invalid"):
            with self.subTest(version=version):
                result, _ = self.run_creation(kind="umbraco", version=version)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("13.3.2 or newer", result.stderr)

    def test_modern_umbraco_keeps_net10(self):
        result, sdk = self.run_creation(kind="umbraco")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("umbraco:net10.0:18.3.1", result.stdout)
        self.assertNotIn("ensure:8.0", result.stdout)
        self.assertIsNone(sdk)

    def test_environment_reaches_the_service_template(self):
        for environment in ("Development", "Test", "Staging", "Production"):
            with self.subTest(environment=environment):
                result, _ = self.run_creation(extra=(
                    "_environmentArg=" + environment +
                    '\ninstall_service() { echo "service-environment:${_environment}"; }'))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("service-environment:" + environment, result.stdout)
        result, _ = self.run_creation(extra="_environmentArg=invalid")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Environment must be", result.stderr)

    def test_umbraco_packages_match_the_runtime(self):
        for version, target in (("13.3.2", "net8.0"), ("17.0.0", "net10.0"),
                                ("18.0.0", "net10.0"), ("18.3.1", "net10.0"),
                                ("19.0.0", "net10.0")):
            with self.subTest(version=version):
                script = """
set -euo pipefail
_solutionFolder=/templates
_apacheDir=/apache
_siteRoot=/site
_project=/site/Example.csproj
_projectName=Example
_publishFolder=_publish
_buildConfig=Debug
_binding=example.test
_createCertificate=y
sudo() { printf '<%s> ' "$@"; printf '\\n'; }
uuidgen() { echo test; }
exclude_from_build() { :; }
"""
                script += "\n_umbracoVersion=" + version + "\n_dotNetVersion=" + target
                script += "\n" + shell_function("create_umbraco_project") + "\ncreate_umbraco_project\n"
                result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("s|DotNetVersion|" + target + "|g", result.stdout)
                for folder in ("wwwroot", "Views", "uSync", "Program.cs", "appsettings.json"):
                    copy = "</templates/csharp/umbraco/project/" + folder + ">"
                    self.assertEqual(copy in result.stdout, int(version.split(".")[0]) >= 18)
                self.assertEqual("<rm> <-rf> <wwwroot> <Views> <appsettings.json> <appsettings.Development.json>"
                                 in result.stdout, int(version.split(".")[0]) >= 18)
                if target == "net8.0":
                    self.assertIn("<Umbraco.Templates::13.3.2>", result.stdout)
                    self.assertNotIn("Umbraco.Cms.DevelopmentMode.Backoffice", result.stdout)
                    for package in ("VNS.Umbraco", "uSync"):
                        self.assertIn("<package> <" + package + "> <-v> <13.0.0>", result.stdout)
                else:
                    self.assertIn("<Umbraco.Templates@" + version + ">", result.stdout)
                    self.assertIn("<Umbraco.Cms.DevelopmentMode.Backoffice> <-v> <" + version + ">", result.stdout)


class DotnetInstallationTests(unittest.TestCase):
    def run_installer(self, runtime):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            host = root / "dotnet"
            host.write_text('#!/bin/bash\ncase "$1" in\n'
                            '--list-sdks) echo "8.0.100 [/sdk]" ;;\n'
                            '--list-runtimes) echo ' + shlex.quote(runtime) + ' ;;\nesac\n')
            host.chmod(0o700)
            helper = (ROOT_DIR / "tests/legacy/lib/dotnet.sh").read_text().replace(
                "_dir=/usr/lib/dotnet", "_dir=" + shlex.quote(directory))
            script = helper + """
sudo() { printf 'sudo:'; printf ' <%s>' "$@"; printf '\\n'; }
curl() { echo download; }
ensure_dotnet_channel 8.0
"""
            return subprocess.run(["bash", "-c", script], capture_output=True, text=True)

    def test_existing_sdk_and_runtime_are_kept(self):
        result = self.run_installer("Microsoft.AspNetCore.App 8.0.0 [/shared]")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("download", result.stdout)

    def test_missing_aspnet_runtime_installs_both_components(self):
        result = self.run_installer("Microsoft.NETCore.App 8.0.0 [/shared]")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("download", result.stdout)
        self.assertIn("<--channel> <8.0> <--install-dir>", result.stdout)
        self.assertIn("<--channel> <8.0> <--runtime> <aspnetcore>", result.stdout)


class ProjectRuntimeTests(unittest.TestCase):
    def test_net8_templates_install_and_select_net8(self):
        helper = (ROOT_DIR / "tests/legacy/lib/dotnet.sh").read_text()
        for framework in ("net8.0", "net10.0", "net11.0"):
            with self.subTest(framework=framework), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                project = root / "example-site.csproj"
                project.write_text("<Project><PropertyGroup><TargetFramework>" + framework +
                                   "</TargetFramework></PropertyGroup></Project>")
                script = helper + """
set -euo pipefail
ensure_dotnet_channel() { echo "ensure:$1"; }
sudo() { "$@"; }
configure_project_dotnet "$1"
"""
                result = subprocess.run(["bash", "-c", script, "test", str(project)],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                if framework == "net8.0":
                    self.assertIn("ensure:8.0", result.stdout)
                    self.assertEqual(json.loads((root / "global.json").read_text())["sdk"]["version"],
                                     "8.0.100")
                else:
                    # Every project gets the .NET it targets; only .NET 8 is pinned to its own SDK
                    self.assertIn("ensure:" + framework[3:], result.stdout)
                    self.assertFalse((root / "global.json").exists())

    def test_all_publish_paths_select_the_project(self):
        for path in ("scripts/publish.sh", "prod-scripts/publish_prod.sh"):
            # publish.sh as it was before it called harbor (compared with harbor site publish in tests/test_site_tools.py)
            legacy = ROOT_DIR / "tests/legacy/solutionfiles/csharp" / path
            text = (legacy if legacy.is_file() else ROOT_DIR / "templates/sites/csharp" / path).read_text()
            self.assertIn('dotnet publish "${_projectName}.csproj"', text)
            runtime_argument = '--runtime "${_runtimeIdentifier}"' if path.startswith("prod-") else '--runtime "$(linux_runtime_identifier)"'
            self.assertIn(runtime_argument, text)
            if path.startswith("prod-"):
                self.assertIn('linux_runtime_identifier "$(remote uname -m)"', text)
                self.assertIn('linux_runtime_identifier)', text)

    def test_linux_runtime_identifier_maps_supported_architectures(self):
        helper = ROOT_DIR / "tests/legacy/lib/dotnet.sh"
        for architecture, expected in (("x86_64", "linux-x64"), ("aarch64", "linux-arm64"), ("arm64", "linux-arm64")):
            result = subprocess.run(
                ["bash", "-c", f'source "{helper}"; linux_runtime_identifier "$1"', "test", architecture],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
        result = subprocess.run(
            ["bash", "-c", f'source "{helper}"; linux_runtime_identifier "$1"', "test", "i686"],
            capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsupported Linux architecture", result.stderr)


if __name__ == "__main__":
    unittest.main()
