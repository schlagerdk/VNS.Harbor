"""Set up a folder that was put in /var/www by hand, like Create site, without overwriting what is in it. From setup_site.sh.

  a C# project (one .csproj): the site's scripts, and a build in _publish unless one is there already
  a build (a dll with its .runtimeconfig.json, in the folder or in _publish): run as it is, nothing is built
  a Python app (as harbor.sites.convert_kind finds one, or harbor.json says): a virtual environment made anew, as one
    copied from another machine does not run here, with the packages in its requirements.txt
  anything else: a static HTML site
Only the service, the Apache config, the certificate and missing scripts are made. The folder's files are not changed,
except that the folder is owned by www-data, as Fix permissions leaves it, a project gets its publish folder left out
of its build, and what macOS left as it copied (._*) is deleted.
"""
import os
from pathlib import Path
import re
import shutil

from harbor.core.bindings import exclude_from_build, site_binding, validate_project_name
from harbor.core.dotnet import runtime_identifier
from harbor.core.names import normalize_site_name
from harbor.core.ports import allocate_port
from harbor.core.site_config import (default_site, install_apache_config, install_service, issue_certificate,
                                     make_default_site)
from harbor.core.system import CommandFailed, Stop
from harbor.core.templates import Site, render
from harbor.server.apache import own_name
from harbor.core.paths import LIB, SITE_TEMPLATES

SOLUTION = SITE_TEMPLATES


def install_missing_scripts(system, site, *kinds):
    """The tools of a kind of site: their names kept for the admin's buttons (migrate.SITE_SCRIPTS)"""
    from harbor.sites.create import install_scripts
    install_scripts(system, site, *kinds)


# Folders not looked in for a project or an app of their own: what a build, a package manager or git put there
LOOKED_PAST = {"venv", ".venv", "node_modules", ".git", "bin", "obj", "scripts"}
# How deep a project is looked for in a folder with none in its root (src/Shop/Shop.csproj)
DEPTH = 3
# What macOS puts beside each file it copies to a disk that is not its own (._app.py), and its Finder's settings
APPLE_DOUBLE = b"\x00\x05\x16\x07"


def plain(paths):
    """Without macOS's own ._files, which are named as what they lie beside (._Shop.csproj)"""
    return sorted(path for path in paths if not path.name.startswith("._"))


def nested_project(root):
    """A .csproj in a folder below, for a folder with none in its root: its path from there, or ''"""
    for directory, folders, files in os.walk(root, followlinks=False):
        here = Path(directory).relative_to(root)
        folders[:] = sorted(name for name in folders if name not in LOOKED_PAST and len(here.parts) < DEPTH)
        for name in sorted(files):
            if name.endswith(".csproj") and not name.startswith("._"):
                return str(here / name)
    return ""


def look_in(root, site):
    """What a folder holds: ('project'|'build'|'python'|'html', project name, publish folder, kind). Stop, with what to
    do about it, where it holds something that cannot be set up as it is."""
    from harbor.sites.convert_kind import SETTINGS, pages, python_app, settings
    root = Path(root)
    try:
        said = settings(root).get("kind", "")
        python = python_app(root)
    except ValueError as error:
        raise Stop(str(error)) from None
    projects = plain(root.glob("*.csproj"))
    if projects and said != "python":
        if len(projects) != 1:
            raise Stop(f"{site} has more than one .csproj. A site needs exactly one project.")
        name = projects[0].stem
        try:
            validate_project_name(name)
        except ValueError as error:
            raise Stop(str(error)) from None
        assembly = re.search(r"<AssemblyName>(.*)</AssemblyName>", projects[0].read_text(errors="replace"))
        if assembly and assembly[1] and assembly[1] != name:
            raise Stop(f"{name}.csproj builds {assembly[1]}.dll. A site's project must build a dll with its own name.")
        kind = "umbraco" if "Umbraco.Cms" in projects[0].read_text(errors="replace") else "empty"
        return "project", name, "_publish", kind
    for folder in (".", "_publish") if said != "python" else ():
        path = root / folder if folder != "." else root
        if not path.is_dir():
            continue
        runtime = next(iter(plain(path.glob("*.runtimeconfig.json"))), None)
        if runtime is None:
            continue
        name = runtime.name[:-len(".runtimeconfig.json")]
        if not (path / f"{name}.dll").is_file():
            continue
        deps = path / f"{name}.deps.json"
        kind = "umbraco" if deps.is_file() and '"Umbraco.Cms/' in deps.read_text(errors="replace") else "empty"
        return "build", name, folder, kind
    if python and said != "csharp":
        return "python", "", "", ""
    if said:
        raise Stop(f"{SETTINGS} says {'a Python app' if said == 'python' else 'a C# site'}, but {site} holds none that Harbor can find.")
    # Set up as an HTML site, Apache would serve what is in the folder to anyone: never source code and its settings
    if (root / "app/app.py").is_file() or (not pages(root) and any(plain([*root.glob("*.py"), *root.glob("app/*.py")]))):
        raise Stop(f'{site} holds Python code, but no app that Harbor can find. Say which it is in {SETTINGS} in the folder: '
                   '{"kind": "python", "app": "app/app.py:app"}')
    if not pages(root):
        nested = nested_project(root)
        if nested:
            raise Stop(f"The project is in a folder below, {nested}. A site's project lies in the site's own folder: "
                       f"move what is in {Path(nested).parent} there, or copy in a published build.")
    return "html", "", ".", ""


def what_is_in(system, site):
    return look_in(system.path(site.site_root), site.name)


def folder_kind(root):
    """What a folder that is not set up holds, for its card in the admin: (its kind, why it cannot be set up or '')"""
    try:
        found, _, _, kind = look_in(root, Path(root).name)
    except Stop as error:
        return "", str(error)
    if found in ("project", "build"):
        return f"{'umbraco' if kind == 'umbraco' else 'C#'} {found}", ""
    return found, ""


def remove_mac_files(system, root):
    """macOS's ._files and .DS_Store deleted: a ._Page.cs is built as code and fails the build, and Apache serves them.
    A ._file only when it is one of macOS's, by its first bytes."""
    count = 0
    for directory, folders, files in os.walk(root, followlinks=False):
        for name in files:
            path = Path(directory, name)
            if path.is_symlink() or not (name == ".DS_Store" or name.startswith("._")):
                continue
            if name.startswith("._"):
                with open(path, "rb") as stream:
                    if stream.read(4) != APPLE_DOUBLE:
                        continue
            path.unlink()
            count += 1
    if count:
        system.say(f"Deleted {count} file{'' if count == 1 else 's'} macOS put there as the folder was copied (._* and .DS_Store)")


def bring_databases(system, site, umbraco):
    """A project's SQLite databases copied to the folder it is published to, where the site runs from and looks for them:
    a build leaves them out, and an Umbraco site would start without its content. Never over one that is there."""
    from harbor.sites.convert import info, settings_files, sqlite_file
    root, publish = system.path(site.site_root).resolve(), system.path(site.publish_root)
    found = set()
    for path in settings_files(system, site.site_root):
        try:
            connections = info().configuration_json(info().read_config_text(path)).get("ConnectionStrings")
        except (OSError, ValueError):
            continue
        for key, value in connections.items() if isinstance(connections, dict) else ():
            provider = str(connections.get(key + "_ProviderName", "")).lower()
            if not isinstance(value, str) or key.lower().endswith("_providername") or info().connection_type(value, provider) != "SQLite":
                continue
            try:
                found.add(os.path.relpath(sqlite_file(system, site.site_root, value, umbraco), site.site_root))
            except Stop:
                continue
    for relative in sorted(found):
        source, target = root / relative, publish / relative
        # Nothing through a symbolic link, out of the site's folder or into another: it is copied as root
        if source.resolve() != source or not target.parent.resolve().is_relative_to(publish.resolve()) or os.path.lexists(target):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # What was not written into the database yet lies beside it (-wal)
        for end in ("", "-wal"):
            beside = source.with_name(source.name + end)
            if beside.is_file() and not beside.is_symlink():
                shutil.copyfile(beside, target.with_name(target.name + end))
        system.say(f"Copied the database {relative} to {site.publish_folder}, where the site runs from")


def bring_media(system, site):
    """An Umbraco project's media copied to the folder it is published to: Umbraco leaves it out of the build. Only files
    that are not there, and nothing through a symbolic link."""
    source, target = system.path(site.site_root) / "wwwroot/media", system.path(site.publish_root) / "wwwroot/media"
    if not source.is_dir() or source.resolve() != system.path(site.site_root).resolve() / "wwwroot/media":
        return
    count = 0
    for directory, folders, files in os.walk(source, followlinks=False):
        folder = target / Path(directory).relative_to(source)
        if not folder.resolve().is_relative_to(system.path(site.publish_root).resolve()):
            folders[:] = []
            continue
        for name in files:
            path = Path(directory, name)
            if path.is_symlink() or not path.is_file() or os.path.lexists(folder / name):
                continue
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, folder / name)
            count += 1
    if count:
        system.say(f"Copied {count} media file{'' if count == 1 else 's'} to {site.publish_folder}, where the site runs from")


def undo_config(system, site):
    """The Apache config of a setup that failed before the site had a service, taken away: the folder is as it was, not
    set up, so Set up site is there to try again"""
    link = system.path(f"/etc/apache2/sites-enabled/{site.name}.conf")
    config = system.path(site.config_path)
    if not config.exists() and not os.path.lexists(link):
        return
    if os.path.lexists(link):
        link.unlink()
    config.unlink(missing_ok=True)
    system.run("systemctl", "reload", "apache2", check=False)


def setup_site(system, name="", binding="", certificate="", environment="", reuse_certificate=False, check=False):
    """reuse_certificate: the certificate the site has already is used, none issued (an HTML site converted to C#:
    harbor.sites.convert_kind). check: wait until it runs and answers, and stop with its log when it does not"""
    if not name:
        name = system.ask("Enter folder name: ").strip()
    try:
        name = normalize_site_name(name)
    except ValueError:
        raise Stop("Invalid site name. Use a DNS name containing only letters, numbers, dots and hyphens.") from None
    from harbor.sites.convert_kind import PYTHON_STEPS, app_on_server, make_python
    site = Site(name)
    root = system.path(site.site_root)
    if not root.is_dir() or root.is_symlink():
        raise Stop(f"{site.site_root} is not a folder.")
    if system.path(site.service_path).exists():
        raise Stop(f"{name} is already set up: it has a service.")

    kind_of_folder, project, publish, kind = what_is_in(system, site)
    site.project_name = project
    site.publish_folder = publish
    site.csharp_kind = kind
    had_config = system.path(site.config_path).exists()
    if had_config:
        if kind_of_folder == "python":
            raise Stop(f"{name} is an HTML site: choose Convert to Python, which keeps its bindings and certificate.")
        if kind_of_folder == "html":
            raise Stop(f"{name} is already set up: it has an Apache config.")
        system.say(f"{name} has an Apache config but no service: the setup is finished and the config is replaced")
    shown = "C#" if kind == "empty" else kind
    if kind_of_folder == "project":
        system.say(f"Found: the {shown} project {project}.csproj")
    elif kind_of_folder == "build":
        system.say(f"Found: the {shown} build {project}.dll in {'the folder' if publish == '.' else publish}")
    elif kind_of_folder == "html":
        system.say("Found: static files, set up as an HTML site")

    if not certificate:
        certificate = system.ask("Create an HTTPS certificate? [Y/n]: ").strip() or "y"
    if certificate.lower() in ("y", "yes"):
        certificate = "y"
    elif certificate.lower() in ("n", "no"):
        certificate = "n"
    else:
        raise Stop("Certificate option must be y or n.")
    if not binding:
        if "." in name:
            binding = system.ask(f"Enter site URL binding (* = answer any name) [{name}]: ").strip() or name
        else:
            binding = system.ask("Enter site URL binding (* = answer any name): ").strip()
    answers_any = binding == "*"
    if answers_any:
        current = default_site(system)
        if current:
            raise Stop(f"{current} already answers any name. Only one site can.")
        binding = own_name(system).lower()
        if certificate == "y" and "." not in binding:
            raise Stop(f"This server's name, {binding}, has no dot, so it cannot get a certificate.")
    try:
        binding = site_binding(binding, http_only=certificate == "n")
    except ValueError as error:
        raise Stop(str(error)) from None
    site.binding = binding
    mine = os.path.realpath(system.path(site.config_path))
    for enabled in sorted(system.path("/etc/apache2/sites-enabled").glob("*.conf")):
        if not os.path.lexists(enabled) or os.path.realpath(enabled) == mine or not enabled.exists():
            continue
        for line in enabled.read_text(errors="replace").splitlines():
            fields = line.split()
            if fields[:1] in (["ServerName"], ["ServerAlias"]) and binding in (field.lower() for field in fields[1:]):
                raise Stop(f"{binding} is already used by {'/' + str(enabled.relative_to(system.root)).lstrip('/')}")
    if kind_of_folder in ("project", "build"):
        environment = environment or ("Production" if kind_of_folder == "build" else "Test")
        if environment not in ("Development", "Test", "Staging", "Production"):
            raise Stop("Environment must be Development, Test, Staging or Production.")
        site.environment = environment

    reservation = None
    build = kind_of_folder == "project" and not system.path(f"{site.publish_root}/{project}.dll").is_file()
    issue = certificate == "y" and not reuse_certificate
    python = kind_of_folder == "python"
    system.plan([*([f"Issue a certificate for {binding}"] if issue else []), *([f"Build the project into {publish}"] if build else []),
                 *(PYTHON_STEPS if python else ["Set up Apache"] if kind_of_folder == "html" else ["Set up Apache and start the service"]),
                 *([f"Check that {name} runs"] if check and kind_of_folder != "html" else [])])
    try:
        remove_mac_files(system, root)
        if kind_of_folder == "html":
            site.doc_root = site.site_root
            if issue:
                system.step(f"Issue a certificate for {binding}")
                issue_certificate(system, site, binding)
            system.step("Set up Apache")
            install_apache_config(system, site, SOLUTION / "html/apache.conf.tpl", certificate=certificate == "y")
            install_missing_scripts(system, site, "common")
        elif python:
            app = app_on_server(system, site)
            if issue:
                system.step(f"Issue a certificate for {binding}")
                issue_certificate(system, site, binding)
            make_python(system, site, app, certificate == "y")
            install_missing_scripts(system, site, "common")
        else:
            kind_folder = SOLUTION / ("csharp/umbraco" if kind == "umbraco" else "csharp")
            site.doc_root = f"{site.publish_root}/wwwroot"
            site.build_config = "Release" if environment == "Production" else "Debug"
            reservation = allocate_port(system, name)
            site.port_http = str(reservation.port)
            system.path(site.doc_root).mkdir(parents=True, exist_ok=True)
            system.path(f"/var/lib/vns-roots/{name}").mkdir(parents=True, exist_ok=True)
            if issue:
                system.step(f"Issue a certificate for {binding}")
                issue_certificate(system, site, binding)
            # A project's own tools (publish, outdated, create_prod, change_env) only for a project: a build is run as it is
            install_missing_scripts(system, site, "common", "service", *(["umbraco"] if kind == "umbraco" else []))
            if kind_of_folder == "project":
                install_missing_scripts(system, site, "csharp")
                csproj = system.path(f"{site.site_root}/{project}.csproj")
                if f"{publish}/**" not in csproj.read_text():
                    system.say(f"Exclude {publish} from the project's build")
                    csproj.write_text(exclude_from_build(csproj.read_text(), publish))
                if system.path(f"{site.publish_root}/{project}.dll").is_file():
                    system.say(f"{publish} already holds a build: it is used as it is")
                else:
                    system.step(f"Build the project into {publish}")
                    identifier = runtime_identifier(system.output("uname", "-m"))
                    system.run("python3", str(LIB / "publish_status.py"), "run", site.site_root, "test", "python3",
                               str(LIB / "build_as.py"), "--", "dotnet", "publish", f"{site.site_root}/{project}.csproj",
                               "-c", site.build_config, f"-p:PublishDir={publish}",
                               f"-p:CustomAfterMicrosoftCommonTargets={LIB}/publish.targets", "--runtime", identifier,
                               "--self-contained", "false", "--nologo", cwd=site.site_root)
                bring_databases(system, site, kind == "umbraco")
                if kind == "umbraco":
                    bring_media(system, site)
            # The service runs as www-data and writes inside the folder it runs from
            system.run("chown", "-R", "www-data:www-data", site.publish_root)
            # And must get to it: a folder copied in can be closed to all but its owner
            if publish != ".":
                system.run("chown", "www-data", site.site_root)
            # Its scripts stay root's, as the admin runs them as root: also where the site runs from its own folder
            scripts = system.path(f"{site.site_root}/scripts")
            if scripts.is_dir():
                system.run("chown", "-R", "root:root", str(scripts))
                system.run("chmod", "-R", "go-w", str(scripts))
            conf = kind_folder / "apache.conf.tpl"
            service = kind_folder / "service.tpl"
            system.step("Set up Apache and start the service")
            install_apache_config(system, site, conf if conf.is_file() else SOLUTION / "csharp/apache.conf.tpl", certificate=certificate == "y")
            install_service(system, site, service if service.is_file() else SOLUTION / "csharp/service.tpl")
            # Its project www-data's too, as New site and Fix permissions leave it
            system.run("env", f"SITE={name}", f"ROOT={site.site_root}", "python3", str(LIB / "site_permissions.py"), check=False)
    except (CommandFailed, RuntimeError, ValueError) as error:
        raise Stop(str(error)) from None
    finally:
        if reservation:
            reservation.release()
        if not had_config and kind_of_folder != "html" and not system.path(site.service_path).exists():
            undo_config(system, site)
    if answers_any:
        try:
            make_default_site(system, site)
        except RuntimeError as error:
            raise Stop(str(error)) from None
    if check and kind_of_folder != "html":
        from harbor.sites.receive_build import check_running
        check_running(system, site, when="after it was set up")
    scheme = "https" if certificate == "y" else "http"
    system.say(f"Site set up: {scheme}://{binding}/ (folder: {name})")
    if answers_any:
        system.say("It also answers any name that no other site has.")
