"""Create a site: an HTML site, a Python app, or a C# site (Umbraco or a dotnet template). From create_site.sh.

The arguments are the script's, in its order, and asked for when not given:
  [folder] [html|python|csharp] [umbraco|empty] [template-version] [project-name] [binding] [publish-folder]
  [Debug|Release] [y|n certificate] [template-name] [Development|Test|Staging|Production] [NuGet-template-package]
"""
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import uuid

from harbor.core.bindings import exclude_from_build, site_binding, validate_project_name, validate_publish_folder
from harbor.core.dotnet import GLOBAL_JSON_NET8, configure_project, ensure_channel, runtime_identifier
from harbor.core.names import normalize_dns_name, normalize_site_name, service_name
from harbor.core.ports import allocate_port
from harbor.core.site_config import (configure_umbraco_https, default_site, install_apache_config, install_service,
                                     issue_certificate, make_default_site)
from harbor.core.system import CommandFailed, Stop
from harbor.core.templates import Site, render
from harbor.server.apache import own_name
from harbor.core.paths import LIB, SITE_TEMPLATES

# The admin site reads these: the Umbraco version a site gets when none is given
DEFAULT_UMBRACO_VERSION = "18.3.1"
DEFAULT_UMBRACO13_VERSION = "13.16.4"
DOTNET_VERSION = "net10.0"
NEW_PUBLISH_FOLDER = "_development"

SOLUTION = SITE_TEMPLATES
SCHEMA_FILES = ("appsettings-schema.json", "appsettings-schema.Umbraco.Cms.json", "appsettings-schema.usync.json", "umbraco-package-schema.json")
TEMPLATE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def ask(system, value, prompt, default=""):
    """As ask in common.sh: only when there is no value; a yes/no question is shown as [Y/n] or [y/N]"""
    if value:
        return value
    if prompt.endswith(" (y/n)") and default in ("y", "Y", "n", "N"):
        prompt = prompt[:-len(" (y/n)")] + (" [Y/n]" if default in ("y", "Y") else " [y/N]")
    elif default:
        prompt += f" [{default}]"
    return system.ask(f"{prompt}: ").strip() or default


def install_scripts(system, site, *kinds):
    """The tools of a kind of site (migrate.SITE_SCRIPTS): Harbor does their work, and their names are kept for the
    admin's buttons. A site never gets a scripts folder of Harbor's."""
    from harbor.state.migrate import SITE_SCRIPTS, born_migrated
    born_migrated(system, site, [name for kind in kinds for name in SITE_SCRIPTS[kind]])


def render_to(system, site, template, target):
    system.path(target).write_text(render(Path(template).read_text(), site))


def edit(system, path, change):
    """A file changed in place with its line endings kept, as sed and perl -i keep them (the bundled views have CRLF)"""
    path = system.path(path)
    with open(path, newline="") as stream:
        text = stream.read()
    with open(path, "w", newline="") as stream:
        stream.write(change(text))


def remove(system, *paths):
    for path in map(system.path, paths):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif os.path.lexists(path):
            path.unlink()


def copy(system, source, target):
    """cp -rf: a folder goes into the target folder, a file replaces the target"""
    source, target = Path(source), system.path(target)
    if source.is_dir():
        shutil.copytree(source, target / source.name, dirs_exist_ok=True)
    else:
        shutil.copyfile(source, target)


SERVICE_STEP = "Set up Apache and start the service"
# The packages the pages of a new Umbraco site are built on, and imported with. Every new site gets them until Settings,
# Packages says otherwise; without both it starts as an empty Umbraco
STANDARD_PACKAGES = ("VNS.Umbraco", "uSync")
ANY_NAME_STEP = "Answer any name that no other site has"


class Creation:
    def __init__(self, system, arguments):
        self.system = system
        given = list(arguments) + [""] * 12
        (self.name, self.type, self.csharp_kind, self.umbraco_version, self.project_name, self.binding, self.publish_arg,
         self.build_config, self.certificate, self.template_name, self.environment_arg, self.template_package) = given[:12]
        if len(arguments) >= 7 and not self.publish_arg and self.type == "csharp":
            self.publish_arg = "."
        self.template_provided = len(arguments) >= 10
        self.dotnet_version = DOTNET_VERSION
        self.reservation = None
        self.found_packages, self.left_out = None, []

    def publish(self, site, project):
        """The build into the publish folder, as the admin's Publish shows it"""
        system = self.system
        system.run("python3", f"{site.harbor_dir}/lib/publish_status.py", "run", site.site_root, "test", "python3",
                   f"{site.harbor_dir}/lib/build_as.py", "--", "dotnet", "publish", project, "-c", site.build_config,
                   f"-p:PublishDir={site.publish_folder}", f"-p:CustomAfterMicrosoftCommonTargets={site.harbor_dir}/lib/publish.targets",
                   "--runtime", runtime_identifier(system.output("uname", "-m")), "--self-contained", "false", "--nologo", cwd=site.site_root)

    def ask_first(self):
        system = self.system
        certificate = ask(system, self.certificate, "Create an HTTPS certificate? (y/n)", "y")
        if certificate.lower() in ("y", "yes"):
            self.certificate = "y"
        elif certificate.lower() in ("n", "no"):
            self.certificate = "n"
        else:
            raise Stop("Certificate option must be y or n.")
        original = ask(system, self.name, "Enter folder name")
        try:
            self.name = normalize_site_name(original)
            if self.project_name == original:
                self.project_name = service_name(self.name)
        except ValueError as error:
            raise Stop(str(error) if original else "No site given.") from None
        if not self.type:
            system.say("Site type:\n  1) html\n  2) python\n  3) csharp")
            choice = system.ask("Choose [1]: ").strip()
            self.type = {"": "html", "1": "html", "html": "html", "2": "python", "python": "python",
                         "3": "csharp", "csharp": "csharp", "c#": "csharp"}.get(choice)
            if not self.type:
                raise Stop(f"Unknown choice: {choice}")
        if self.type == "csharp":
            self.project_name = ask(system, self.project_name, "Enter C# project name", service_name(self.name))
            try:
                validate_project_name(self.project_name)
            except ValueError as error:
                raise Stop(str(error)) from None
        self.binding = ask(system, self.binding, "Enter site URL binding (* = answer any name)", self.name if "." in self.name else "")
        # * is the site that answers any name no other site has, like Apache's own default site. Its binding is this
        # server's own name, which can have a certificate when it is a public name with a dot.
        self.answers_any = self.binding == "*"
        if self.answers_any:
            current = default_site(system)
            if current:
                raise Stop(f"{current} already answers any name. Only one site can: delete it or give it a binding first.")
            self.binding = own_name(system)
            if self.certificate == "y" and "." not in self.binding:
                raise Stop(f"This server's name, {self.binding}, has no dot, so it cannot get a certificate. Answer n to the "
                           "certificate question, or set a full name with hostnamectl.")
        try:
            # A site without a certificate may use a name without a dot
            self.binding = site_binding(self.binding, http_only=self.certificate == "n")
        except ValueError as error:
            raise Stop(str(error)) from None
        self.site = Site(self.name, binding=self.binding, project_name=self.project_name)
        if system.path(self.site.service_path).exists():
            raise Stop(f"A service already uses this site's canonical name: {self.site.service_name}")

    def chosen_packages(self):
        """The packages this new Umbraco site gets beside VNS.Harbor (Settings, Packages), each at the newest version that
        fits it: [(name, version)], looked up once. "" for a standard one without: it is tried as before. Another is
        left out, and said"""
        if self.found_packages is None:
            online = library("online_packages")
            settings, folder = local_paths(self.system)
            self.found_packages, self.left_out = [], []
            for entry in local_packages().for_new_sites(settings):
                name, standard = entry["name"], entry["name"] in STANDARD_PACKAGES
                if name == "VNS.Harbor":
                    continue
                version, why = "", f"no version of it fits Umbraco {self.umbraco_version}"
                try:
                    # Umbraco 13's two are at the version its project has always been made with
                    version = "13.0.0" if standard and self.dotnet_version == "net8.0" and not local_packages().has(name, folder) else \
                        online.version_for(name, self.umbraco_version, self.dotnet_version, online=entry["online"], folder=folder)
                except online.ERRORS as error:
                    why = f"nuget.org could not be asked: {error}"
                if version or standard:
                    self.found_packages.append((name, version))
                else:
                    self.left_out.append(f"{name} was not added, as {why}. Add it later, with Add under NuGet packages")
        return self.found_packages

    def certificate_step(self):
        return [f"Issue a certificate for {self.binding}"] if self.certificate == "y" else []

    def plan(self):
        """All the steps of the site's creation, once every answer is given, so the admin's window shows those to come"""
        if self.type == "html":
            steps = ["Create html", *self.certificate_step(), "Set up Apache"]
        elif self.type == "python":
            steps = [*self.certificate_step(), "Create python app and virtual environment", SERVICE_STEP]
        elif self.csharp_kind == "umbraco":
            major = int(self.umbraco_version.split(".")[0])
            steps = [*self.certificate_step(), "Create new umbraco instance in folder",
                     *(f"Install {name}" for name, _ in self.chosen_packages() if name in STANDARD_PACKAGES), *(["Install VNS.Harbor"] if major >= 18 else []),
                     *(f"Install {name}" for name, _ in self.chosen_packages() if name not in STANDARD_PACKAGES),
                     "Publish site", SERVICE_STEP]
        else:
            steps = [*([self.template_package_step()] if self.umbraco_version else []), *self.certificate_step(),
                     f"Create .NET project from template: {self.template_name}", f"Build {self.project_name}", SERVICE_STEP]
        if self.answers_any:
            steps.append(ANY_NAME_STEP)
        self.system.plan(steps)

    def template_package_step(self):
        return f"Install template package: {self.template_package}@{self.umbraco_version}"

    def https(self):
        if self.certificate == "y":
            self.system.step(self.certificate_step()[0])
            issue_certificate(self.system, self.site, self.binding)

    def port(self):
        self.reservation = allocate_port(self.system, self.name)
        self.site.port_http = str(self.reservation.port)

    def create_html(self):
        system, site = self.system, self.site
        site.doc_root = site.site_root
        self.plan()
        system.step("Create html")
        system.path(site.doc_root).mkdir(parents=True, exist_ok=True)
        render_to(system, site, SOLUTION / "html/site/index.html", f"{site.doc_root}/index.html")
        # Apache serves it as www-data, which owns what it serves, as Fix permissions leaves it (else only root may change it)
        system.run("chown", "-R", "www-data:www-data", site.doc_root)
        self.https()
        system.step("Set up Apache")
        install_apache_config(system, site, SOLUTION / "html/apache.conf.tpl", certificate=self.certificate == "y")
        install_scripts(system, site, "common")

    def create_python(self):
        system, site = self.system, self.site
        site.doc_root = f"{site.site_root}/wwwroot"
        self.plan()
        self.port()
        for folder in (f"{site.site_root}/app", site.doc_root, f"/var/lib/vns-roots/{self.name}"):
            system.path(folder).mkdir(parents=True, exist_ok=True)
        self.https()
        system.step("Create python app and virtual environment")
        for template in sorted((SOLUTION / "python/app").iterdir()):
            render_to(system, site, template, f"{site.site_root}/app/{template.name}")
        system.run("python3", "-m", "venv", f"{site.site_root}/venv")
        system.run(f"{site.site_root}/venv/bin/pip", "install", "-r", f"{site.site_root}/app/requirements.txt")
        # Its wwwroot too, as Fix permissions leaves it: Apache serves it, and the app may write there
        system.run("chown", "-R", "www-data:www-data", f"{site.site_root}/app", f"{site.site_root}/venv", site.doc_root)
        system.step(SERVICE_STEP)
        install_scripts(system, site, "common", "service", "python")
        install_apache_config(system, site, SOLUTION / "python/apache.conf.tpl", certificate=self.certificate == "y")
        install_service(system, site, SOLUTION / "python/service.tpl")

    def create_csharp(self):
        system, site = self.system, self.site
        kind_folder = SOLUTION / "csharp"
        project = f"{site.site_root}/{self.project_name}.csproj"
        self.csharp_kind = ask(system, self.csharp_kind, "C# site kind (umbraco/empty)", "umbraco")
        if self.csharp_kind not in ("umbraco", "empty"):
            raise Stop("C# site kind must be umbraco or empty.")
        site.csharp_kind = self.csharp_kind
        # A new site is where development happens: Development, published to _development
        publish = ask(system, self.publish_arg, "Enter local publish folder", NEW_PUBLISH_FOLDER)
        try:
            validate_publish_folder(publish)
        except ValueError as error:
            raise Stop(str(error)) from None
        site.publish_folder = publish
        site.build_config = ask(system, self.build_config, "Build configuration (Debug/Release)", "Debug")
        if site.build_config not in ("Debug", "Release"):
            raise Stop("Build configuration must be Debug or Release")
        site.environment = self.environment_arg or ("Development" if site.build_config == "Debug" else "Production")
        if site.environment not in ("Development", "Test", "Staging", "Production"):
            raise Stop("Environment must be Development, Test, Staging or Production.")
        site.doc_root = f"{site.publish_root}/wwwroot"

        if self.csharp_kind == "umbraco":
            version = ask(system, self.umbraco_version, "Set umbraco version", DEFAULT_UMBRACO_VERSION)
            kind_folder = SOLUTION / "csharp/umbraco"
            if version == "13" or version.startswith("13."):
                version = DEFAULT_UMBRACO13_VERSION if version == "13" else version
                match = re.fullmatch(r"13\.([0-9]+)\.([0-9]+)", version)
                if not match or (int(match[1]), int(match[2])) < (3, 2):
                    raise Stop("Umbraco 13 requires version 13.3.2 or newer for VNS.Umbraco.")
                self.dotnet_version = "net8.0"
            elif re.match(r"(19|[2-9][0-9])\.", version):
                # Umbraco 19 targets .NET 11: its packages do not install in a net10.0 project
                self.dotnet_version = "net11.0"
            # The .NET the site builds on, installed first when it is not here (as after Remove in Server tools):
            # without it the Umbraco template says only "is not supported", and the site is left half made
            ensure_channel(system, self.dotnet_version.removeprefix("net"))
            self.umbraco_version = site.umbraco_version = version
        else:
            # An SDK for dotnet new: the default .NET, installed when it is not here. The project's own .NET follows
            # from it (configure_project).
            ensure_channel(system, self.dotnet_version.removeprefix("net"))
            if not self.template_provided:
                self.template_name = ask(system, self.template_name, "Template name (optional)", "web")
            self.template_name = self.template_name or "web"
            if not TEMPLATE_NAME.fullmatch(self.template_name):
                raise Stop("Invalid template name. Use letters, numbers, dots, hyphens or underscores.")
            if self.umbraco_version:
                if (not re.fullmatch(r"[0-9][A-Za-z0-9.+-]*", self.umbraco_version)
                        or not TEMPLATE_NAME.fullmatch(self.template_package)):
                    raise Stop("A template version requires a valid NuGet template package (argument 12) and version.")
                self.plan()
                system.step(self.template_package_step())
                system.run("dotnet", "new", "install", f"{self.template_package}@{self.umbraco_version}", "--force")
        site.dotnet_version = self.dotnet_version
        if not (self.csharp_kind == "empty" and self.umbraco_version):
            self.plan()

        self.port()
        for folder in (site.site_root, site.doc_root):
            system.path(folder).mkdir(parents=True, exist_ok=True)
        self.https()
        system.path(f"/var/lib/vns-roots/{self.name}").mkdir(parents=True, exist_ok=True)
        install_scripts(system, site, "common", "service", "csharp", *(["umbraco"] if self.csharp_kind == "umbraco" else []))

        if self.csharp_kind == "umbraco":
            if self.dotnet_version == "net8.0":
                system.path(f"{site.site_root}/global.json").write_text(GLOBAL_JSON_NET8)
            self.create_umbraco_project(project)
        else:
            system.step(f"Create .NET project from template: {self.template_name}")
            system.run("dotnet", "new", self.template_name, "--name", self.project_name, "--output", ".", "--force", cwd=site.site_root)
            if not system.path(project).is_file():
                raise Stop(f"Template '{self.template_name}' did not create {self.project_name}.csproj; a runnable C# site project is required.")
            edit(system, project, lambda text: exclude_from_build(text, site.publish_folder))
            configure_project(system, project)
            system.step(f"Build {self.project_name}")
            self.publish(site, project)
            remove(system, f"{site.site_root}/bin", f"{site.site_root}/obj")

        # The service runs as www-data and needs to write inside the publish folder only
        system.run("chown", "-R", "www-data:www-data", f"{site.site_root}/{site.publish_folder}")
        system.step(SERVICE_STEP)
        conf, service = kind_folder / "apache.conf.tpl", kind_folder / "service.tpl"
        install_apache_config(system, site, conf if conf.is_file() else SOLUTION / "csharp/apache.conf.tpl", certificate=self.certificate == "y")
        if self.csharp_kind == "umbraco":
            self.connect_package(site)
        install_service(system, site, service if service.is_file() else SOLUTION / "csharp/service.tpl")
        # Its project www-data's too, as Fix permissions leaves it, so it can be changed as the site's files are (a
        # Samba share as www-data, the browser, SFTP): obj and bin stay the build user's (lib/site_permissions.py)
        system.run("env", f"SITE={self.name}", f"ROOT={site.site_root}", "python3", str(LIB / "site_permissions.py"))

    def create_umbraco_project(self, project):
        system, site = self.system, self.site
        files = SOLUTION / "csharp/umbraco/project"
        publish = f"{site.site_root}/{site.publish_folder}"
        major = int(self.umbraco_version.split(".")[0])
        root = site.site_root

        system.step("Create new umbraco instance in folder")
        package = f"Umbraco.Templates{'::' if self.dotnet_version == 'net8.0' else '@'}{self.umbraco_version}"
        system.run("dotnet", "new", "install", package, "--force", cwd=root)
        system.run("dotnet", "new", "umbraco", "--force", cwd=root)
        for template_project in system.path(root).glob("*.csproj"):
            template_project.unlink()
        system.say("Remove central package management from template (our csproj sets versions itself)")
        remove(system, *(f"{root}/{name}" for name in ("Directory.Packages.props", "Directory.Build.props", "Directory.Build.targets")))
        if major >= 18:
            system.say("Add bundled Program.cs")
            # Its data protection keys are kept under the project's name, as its .csproj has it
            system.path(f"{root}/Program.cs").write_text((files / "Program.cs").read_text().replace("CSharpProjectName", self.project_name))
        system.say("Add project file (replace umbraco and .NET version)")
        text = (files / "UmbracoCoreProjectName.csproj").read_text()
        text = text.replace("UmbracoCoreInstallVersion", self.umbraco_version).replace("DotNetVersion", self.dotnet_version)
        system.path(project).write_text(exclude_from_build(text, site.publish_folder))
        if major >= 17:
            system.run("dotnet", "add", "package", "Umbraco.Cms.DevelopmentMode.Backoffice", "-v", self.umbraco_version, cwd=root)
        standard = [item for item in self.chosen_packages() if item[0] in STANDARD_PACKAGES]
        # The pages Harbor gives a new site use VNS.Umbraco, and their document types are imported by uSync
        pages = major >= 18 and len(standard) == len(STANDARD_PACKAGES)
        for package, version in standard:
            system.step(f"Install {package}")
            # The newest for this Umbraco: without a version dotnet takes the newest of all, and uSync 19 needs the .NET of
            # Umbraco 19, so an Umbraco 18 site could not be made
            version = version or newest_package_version(system, root, package, major)
            if not version:
                system.warn(f"No version of {package} was found for Umbraco {major}: the newest is tried")
            system.run("dotnet", "add", "package", package, *(["-v", version] if version else []), cwd=root)
        if major >= 18:
            # VNS Harbor in the backoffice (the Backend login and the sync dashboard), for Umbraco 18 and newer: its versions
            # follow Umbraco's. A site is made also when it cannot be added, for instance before it is on the package source.
            system.step("Install VNS.Harbor")
            # Only a version made for this Umbraco: dotnet add package takes the newest, also one for an older Umbraco,
            # which writes it into the project though its restore fails (exit 0), and then the site cannot be built
            version = local_package_version(system, "VNS.Harbor", self.umbraco_version)
            if version is None:
                version = newest_package_version(system, root, "VNS.Harbor", major)
            if not version:
                system.warn(f"VNS.Harbor has no version for Umbraco {major} yet. Add it to the project later: dotnet add package VNS.Harbor")
            elif not system.run("dotnet", "add", "package", "VNS.Harbor", "-v", version, cwd=root, check=False).ok:
                system.warn("VNS.Harbor could not be added. Add it to the project later: dotnet add package VNS.Harbor")
        for package, version in self.chosen_packages():
            if package in STANDARD_PACKAGES:
                continue
            system.step(f"Install {package}")
            if not system.run("dotnet", "add", "package", package, "-v", version, cwd=root, check=False).ok:
                system.warn(f"{package} could not be added. Add it to the project later, with Add under NuGet packages")
        for text in self.left_out:
            system.warn(text)
        if major >= 18:
            system.say("Delete default wwwroot, views and default settings" if pages else "Delete default settings")
            remove(system, *(f"{root}/{name}" for name in (*(("wwwroot", "Views") if pages else ()), "appsettings.json", "appsettings.Development.json")))
        remove(system, f"{root}/Properties", f"{root}/.gitignore", *(f"{root}/{name}" for name in SCHEMA_FILES if name != "appsettings-schema.usync.json"))

        system.step("Publish site")
        self.publish(site, project)
        system.say("Delete bin and schema files")
        remove(system, f"{root}/bin", *(f"{root}/{name}" for name in SCHEMA_FILES), *(f"{publish}/{name}" for name in SCHEMA_FILES))
        if major >= 18:
            system.say("Add bundled appsettings.json")
            text = (files / "appsettings.json").read_text().replace("FolderName", self.binding).replace("UUID", str(uuid.uuid4()))
            system.path(f"{publish}/appsettings.json").write_text(text)
        if self.certificate == "n":
            configure_umbraco_https(system, f"{publish}/appsettings.json", self.binding, False)
        if major >= 18 and not pages:
            system.say("The views and document types Harbor puts in a new site need both VNS.Umbraco and uSync, which new sites do not get (Settings, Packages): it starts as an empty Umbraco")
        if pages:
            system.say("Add default wwwroot, views and uSync")
            for folder in ("wwwroot", "Views", "uSync"):
                copy(system, files / folder, publish)
            # The template's cache stamp becomes the time the site was made, so its CSS and scripts load fresh
            stamp = f"{datetime.now():%Y%m%d%H%M}"
            edit(system, f"{publish}/Views/ROOT.cshtml",
                 lambda text: re.sub(r'(var cacheDate = ")[0-9]{12}(")', lambda match: f"{match[1]}{stamp}{match[2]}", text))

    def connect_package(self, site):
        """Its VNS.Harbor connected to this Harbor before it starts, as a publish does: it said Not connected to Harbor
        until it was published again"""
        from harbor.umbraco import backoffice
        if not backoffice.uses_package(self.system, site):
            return
        try:
            backoffice.connect(self.system, site.name, folder=f"{site.site_root}/{site.publish_folder}")
        except (Stop, OSError) as error:
            self.system.warn(f"The site's connection to Harbor was not written: {error}")

    def run(self):
        system = self.system
        self.ask_first()
        create = {"html": self.create_html, "python": self.create_python, "csharp": self.create_csharp}.get(self.type)
        if create is None:
            raise Stop(f"Unknown site type: {self.type}")
        # A command that fails leaves the site half made, as the script's trap said; a refusal stops before that
        try:
            create()
        except CommandFailed as error:
            self.incomplete(str(error), error.result.returncode or 1)
        except (OSError, RuntimeError, ValueError) as error:
            self.incomplete(str(error), 1)
        finally:
            if self.reservation:
                self.reservation.release()
        if self.answers_any:
            system.step(ANY_NAME_STEP)
            try:
                make_default_site(system, self.site)
            except RuntimeError as error:
                raise Stop(str(error)) from None
        scheme = "https" if self.certificate == "y" else "http"
        system.say(f"Site created: {scheme}://{self.binding}/ (folder: {self.name})")
        if self.answers_any:
            warning = " Browsers warn for names that are not in its certificate." if scheme == "https" else ""
            system.say(f"It also answers any name that no other site has, like {scheme}://<server-ip>/.{warning}")
        if self.type == "csharp":
            from harbor.state.migrate import server_migrated
            system.say("Use Add environment in the admin when you want a production target for this site." if server_migrated(system)
                       else f"Run {self.site.site_root}/scripts/create_prod.sh when you want a production target for this site.")

    def incomplete(self, message, code):
        if message:
            self.system.warn(message)
        self.system.warn(f"Site is incomplete - run ./delete_site.sh {self.name} n to clean up")
        raise Stop("", code)


def name_problem(system, name):
    """Why a new site cannot have the folder name typed, or "" when it can: one it cannot have, or one a site or an
    environment here has already (its folder, service, Apache config or Harbor's records, by the name or the service
    name made from it). Its New site dialog asks it while the name is typed (harbor site name-check)"""
    from harbor.sites.rename import unit_taken
    try:
        name = normalize_site_name(name.strip())
        unit = service_name(name)
    except ValueError as error:
        return str(error)
    taken = unit_taken(system, name) or (unit_taken(system, unit) if unit != name else "")
    return f"{name} is taken here already: {taken} exists." if taken else ""


def create_site(system, arguments=()):
    Creation(system, arguments).run()


def local_packages():
    """lib/local_packages.py: the NuGet packages on this server itself"""
    return library("local_packages")


def library(name):
    spec = importlib.util.spec_from_file_location(f"vns_create_{name}", LIB / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_paths(system):
    """Where what new sites get is chosen, and where the packages are"""
    module = local_packages()
    return system.path(module.SETTINGS), system.path(module.FEED)


def local_package_version(system, name, umbraco):
    """The newest version of a package that came with Harbor for this Umbraco ("" when it has none for it), or None when
    the package is not on this server"""
    module = local_packages()
    feed = system.path(module.FEED)
    return module.newest(name, umbraco, folder=feed) if module.has(name, feed) else None


def newest_package_version(system, root, name, major):
    """The newest released version of a package whose versions follow Umbraco's, for an Umbraco major version, or nothing"""
    result = system.run("dotnet", "package", "search", name, "--exact-match", "--format", "json", cwd=root, check=False, capture=True)
    try:
        found = json.loads(result.stdout or "{}")
    except ValueError:
        return ""
    versions = [package.get("version", "") for source in found.get("searchResult", []) for package in source.get("packages", [])
                if package.get("id", "").lower() == name.lower()]
    versions = [version for version in versions if re.fullmatch(r"[0-9]+(\.[0-9]+)*", version) and int(version.split(".")[0]) == major]
    return max(versions, key=lambda version: [int(part) for part in version.split(".")], default="")
