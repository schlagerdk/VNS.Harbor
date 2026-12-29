"""An HTML site whose folder now holds an app, made a site of that kind: its bindings, aliases and certificate kept.

  Python  an app in the folder or in app/: app.py, main.py, wsgi.py or asgi.py with the app in it, or Django (manage.py
          and its project's wsgi.py). A virtual environment with its requirements.txt; gunicorn runs it, with uvicorn's
          worker for an ASGI app (FastAPI, Starlette, Quart, Litestar). Its service and Apache config as New site makes
          a Python site's.
  C#      a project (.csproj), built into _publish, or a build, run as it is: as Set up site sets one up.

The site's card offers it (Convert to Python…, Convert to C#…) where its folder holds one and it has no service yet.

And back: a Python or C# site whose folder now holds HTML pages (an index.html) and no app, made an HTML site again
(Convert to HTML…, harbor site convert-kind --to html): its service stopped and removed, its Apache config an HTML
site's with the folder as its document root, its bindings, aliases, certificate and Blocking kept. What the app left in
the folder (app/, venv/, harbor.json, its data) would be served as files then: it is moved out of the folder, to
/var/lib/harbor/converted/<site>/<time>/, or deleted. A folder of static files only (css/, images/) stays.

What Harbor would guess may be said in harbor.json in the site's folder, each key optional:
  {"kind": "python",                       python or csharp: what it is made, whatever else the folder holds
   "app": "app/app.py:app",                 the app's file and the object gunicorn runs (:app when left out)
   "asgi": false,                           true: an ASGI app (FastAPI, Starlette), run with uvicorn's worker
   "requirements": "app/requirements.txt",  the packages installed in its virtual environment
   "wwwroot": "wwwroot"}                    the folder Apache serves files from
Paths are the site folder's own. No secrets in it: while the site is HTML, Apache serves every file in its folder.
"""
import json
from pathlib import Path
import re

from harbor.core.bindings import replace_server_aliases, server_aliases_from_config
from harbor.core.names import normalize_site_name
from harbor.core.paths import SITE_TEMPLATES
from harbor.core.ports import allocate_port
from harbor.core.site_config import SSL_ON, http_only, install_apache_config, read_template
from harbor.core.system import CommandFailed, Stop
from harbor.core.templates import Site, render

ENTRY_FILES = ("app.py", "main.py", "wsgi.py", "asgi.py")
# The frameworks whose app is ASGI: run with uvicorn's worker
ASGI = re.compile(r"\b(FastAPI|Starlette|Quart|Litestar)\s*\(|get_asgi_application\s*\(")
# The app made in the file: app = Flask(__name__), application = get_wsgi_application(), api = FastAPI()
APP_OBJECT = re.compile(r"^(\w+)\s*(?::\s*\w+\s*)?=\s*(?:[\w.]+\.)?(Flask|FastAPI|Starlette|Quart|Litestar|Bottle|Falcon|App|get_wsgi_application|"
                        r"get_asgi_application|create_app|make_app)\s*\(", re.M)
LEFT_OUT = {"venv", ".venv", "node_modules", ".git", "scripts"}


SETTINGS = "harbor.json"
KEYS = {"kind": str, "app": str, "asgi": bool, "requirements": str, "wwwroot": str}


def inside(root, relative):
    """A path the settings give, in the site's folder: never outside it"""
    path = Path(relative)
    if not relative or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{SETTINGS}: {relative} is not a path in the site's folder")
    return Path(root) / path


def requirements_file(root):
    """The requirements.txt a Python site's packages come from, or None: what harbor.json says, else app/'s, else the
    one in its folder (a site converted with its app there)"""
    root = Path(root)
    try:
        given = settings(root).get("requirements")
        path = inside(root, given) if given else None
    except ValueError:
        path = None
    return next((candidate for candidate in (path, root / "app/requirements.txt", root / "requirements.txt")
                 if candidate and candidate.is_file()), None)


def settings(root):
    """What harbor.json in the site's folder says, checked: {} when there is none. ValueError when it is wrong."""
    path = Path(root) / SETTINGS
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(f"{SETTINGS} is not JSON: {error}") from None
    if not isinstance(found, dict):
        raise ValueError(f"{SETTINGS} is an object, such as {{\"kind\": \"python\"}}")
    for key, value in found.items():
        if key not in KEYS:
            raise ValueError(f"{SETTINGS}: {key} is not one of {', '.join(KEYS)}")
        if not isinstance(value, KEYS[key]):
            raise ValueError(f"{SETTINGS}: {key} is {'true or false' if KEYS[key] is bool else 'text'}")
    if found.get("kind", "python") not in ("python", "csharp"):
        raise ValueError(f"{SETTINGS}: kind is python or csharp")
    for key in ("requirements", "wwwroot"):
        if key in found:
            inside(root, found[key])
    if "app" in found:
        file, _, name = found["app"].partition(":")
        if not file.endswith(".py") or (name and not name.isidentifier()):
            raise ValueError(f"{SETTINGS}: app is the app's file and its object, such as app/app.py:app")
        inside(root, file)
    return found


def python_app(root):
    """The Python app in a site's folder: {folder, module, object, asgi, requirements}, or None. What harbor.json says
    goes before what is guessed."""
    root = Path(root)
    given = settings(root)
    found = given_app(root, given) if "app" in given else guessed_app(root)
    if found and "asgi" in given:
        found["asgi"] = given["asgi"]
    if found and "requirements" in given:
        found["requirements"] = str(inside(root, given["requirements"]))
    return found


def given_app(root, given):
    file, _, name = given["app"].partition(":")
    path = inside(root, file)
    if not path.is_file():
        raise ValueError(f"{SETTINGS}: there is no {file}")
    requirements = next((str(candidate) for candidate in (path.parent / "requirements.txt", root / "requirements.txt") if candidate.is_file()), "")
    return {"folder": str(path.parent), "module": path.stem, "object": name or "app", "asgi": bool(ASGI.search(path.read_text(errors="replace"))),
            "requirements": requirements}


def guessed_app(root):
    candidates = [(folder, name) for folder in (root / "app", root) for name in ENTRY_FILES]
    # Django: manage.py, and its project's wsgi.py (or asgi.py) in a folder of its own
    if (root / "manage.py").is_file():
        for package in sorted(path for path in root.iterdir() if path.is_dir() and not path.is_symlink() and path.name not in LEFT_OUT):
            candidates += [(root, f"{package.name}/wsgi.py"), (root, f"{package.name}/asgi.py")]
    for folder, name in candidates:
        path = folder / name
        if not path.is_file() or path.is_symlink():
            continue
        text = path.read_text(errors="replace")
        found = APP_OBJECT.search(text)
        if not found:
            continue
        module = name[:-len(".py")].replace("/", ".")
        requirements = next((str(candidate) for candidate in (folder / "requirements.txt", root / "requirements.txt") if candidate.is_file()), "")
        return {"folder": str(folder), "module": module, "object": found.group(1), "asgi": bool(ASGI.search(text) or name.endswith("asgi.py")),
                "requirements": requirements}
    return None


def csharp_in(root):
    """A C# project or build in a site's folder: its project's name, or None"""
    root = Path(root)
    projects = sorted(path for path in root.glob("*.csproj") if path.is_file() and not path.name.startswith("._"))
    if len(projects) == 1:
        return projects[0].stem
    for folder in (root, root / "_publish"):
        for runtime in sorted(folder.glob("*.runtimeconfig.json")) if folder.is_dir() else []:
            name = runtime.name[:-len(".runtimeconfig.json")]
            if (folder / f"{name}.dll").is_file():
                return name
    return None


# The static files an HTML site served from its folder's root: asked, as it is converted, whether they go to wwwroot,
# are deleted or stay where they are (they are not served from there any more)
STATIC = {".html", ".htm", ".css", ".js", ".mjs", ".map", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".avif", ".txt", ".xml",
          ".webmanifest", ".woff", ".woff2", ".ttf", ".pdf"}
NOT_STATIC = {"requirements.txt"}
ROOT_FILES = ("move", "delete", "keep")


def root_files(root):
    """The static files in a site folder's root, by name"""
    root = Path(root)
    return sorted(path.name for path in root.iterdir() if path.is_file() and not path.is_symlink() and not path.name.startswith(".")
                  and path.suffix.lower() in STATIC and path.name.lower() not in NOT_STATIC) if root.is_dir() else []


def static_folder(root, kind):
    """Where an app's static files are served from: wwwroot beside a Python app or a C# project, in a build's own folder,
    or where harbor.json says"""
    root = Path(root)
    given = settings(root)
    if "wwwroot" in given:
        return inside(root, given["wwwroot"])
    if kind == "csharp" and not any(root.glob("*.csproj")):
        build = next((folder for folder in (root, root / "_publish") if folder.is_dir() and any(folder.glob("*.runtimeconfig.json"))), root)
        return build / "wwwroot"
    return root / "wwwroot"


def handle_root_files(system, root, kind, choice):
    """The static files in the folder's root moved to where the app serves them, deleted, or kept as they are"""
    names = root_files(root)
    if not names or choice == "keep":
        if names:
            system.say(f"Kept in the folder's root, no longer served: {', '.join(names)}")
        return
    if choice == "delete":
        for name in names:
            (root / name).unlink()
        system.say(f"Deleted: {', '.join(names)}")
        return
    target = static_folder(root, kind)
    target.mkdir(parents=True, exist_ok=True)
    moved, kept = [], []
    for name in names:
        if (target / name).exists():
            kept.append(name)
        else:
            (root / name).rename(target / name)
            moved.append(name)
    if moved:
        system.say(f"Moved to {target.name}: {', '.join(moved)}")
    if kept:
        system.warn(f"Left in the folder's root, as {target.name} has its own: {', '.join(kept)}")


def convertible(root, config, service):
    """What an HTML site's folder now holds, to be made a site of: "python", "csharp" or "" (a site that is not HTML,
    or holds static files only). Paths, so the admin asks it as Harbor does."""
    if not Path(config).is_file() or Path(service).exists() or not Path(root).is_dir():
        return ""
    try:
        kind, python = settings(root).get("kind", ""), python_app(root)
    except ValueError:
        # A wrong harbor.json: offered as Harbor guesses, and Convert says what is wrong with it
        kind, python = "", guessed_app(root)
    if kind == "csharp":
        return "csharp" if csharp_in(root) else ""
    if python:
        return "python"
    return "csharp" if kind != "python" and csharp_in(root) else ""


def service_text(site, app):
    """The Python site's service, as New site makes it, running this app"""
    text = render(read_template(SITE_TEMPLATES / "python/service.tpl"), site)
    worker = "-k uvicorn.workers.UvicornWorker " if app["asgi"] else ""
    text = re.sub(r"(?m)^WorkingDirectory=.*$", f"WorkingDirectory={app['folder']}", text)
    return re.sub(r"(?m)^ExecStart=.*$", f"ExecStart={site.site_root}/venv/bin/gunicorn --bind 127.0.0.1:{site.port_http} {worker}{app['module']}:{app['object']}", text)


def convert(system, name, files="keep"):
    """files: what is done with the static files in the folder's root (ROOT_FILES)"""
    if files not in ROOT_FILES:
        raise Stop("The files in the folder's root are moved, deleted or kept: move, delete or keep.")
    try:
        name = normalize_site_name(name)
    except ValueError:
        raise Stop("Invalid site name. Use a DNS name containing only letters, numbers, dots and hyphens.") from None
    site = Site(name)
    root, config = system.path(site.site_root), system.path(site.config_path)
    try:
        settings(root)
    except ValueError as error:
        raise Stop(str(error)) from None
    kind = convertible(root, config, system.path(site.service_path))
    if not kind:
        if system.path(site.service_path).exists():
            raise Stop(f"{name} runs as a service already: only an HTML site is converted.")
        raise Stop(f"{name} holds no Python app or C# project or build to make it a site of.")
    old = config.read_text()
    binding = next((line.split()[1] for line in old.splitlines() if line.split()[:1] == ["ServerName"] and len(line.split()) > 1), name).lower()
    https = bool(SSL_ON.search(old))
    aliases = server_aliases_from_config(old, binding, not https)
    site.binding = binding
    handle_root_files(system, root, kind, files)
    if kind == "csharp":
        from harbor.sites.setup import setup_site
        system.say(f"{name} holds a C# {'project' if any(root.glob('*.csproj')) else 'build'}: it is set up as Set up site sets one up")
        setup_site(system, name, binding, "y" if https else "n", reuse_certificate=True)
    else:
        app = app_on_server(system, site)
        system.plan(PYTHON_STEPS)
        make_python(system, site, app, https)
    if aliases:
        # Its aliases as they were: the new config has its binding alone
        text = config.read_text()
        config.write_text(replace_server_aliases(text, aliases))
        system.run("apache2ctl", "configtest")
        system.run("systemctl", "reload", "apache2")
    system.say(f"{name} is a {'Python' if kind == 'python' else 'C#'} site now: {'https' if https else 'http'}://{binding}/"
               + (f" (aliases: {' '.join(aliases)})" if aliases else ""))


PYTHON_STEPS = ["Make its virtual environment and install its packages", "Set up its service and Apache"]


def app_on_server(system, site):
    """The Python app in the site's folder, its paths as the server has them (system.path may put the server's folders
    elsewhere), and the site's document root set to where its static files are"""
    root = system.path(site.site_root)
    site.doc_root = site.site_root + str(static_folder(root, "python"))[len(str(root)):]
    return {key: (site.site_root + value[len(str(root)):] if key in ("folder", "requirements") and value else value)
            for key, value in python_app(root).items()}


def clear_venv(system, site, app):
    """A virtual environment that came with the folder does not run here (its programs name the machine it was made on, and
    its links are often lost on the way): it is made anew. Without a requirements.txt nothing else tells its packages, so
    it is kept beside the new one. The options for python3 -m venv."""
    old = system.path(f"{site.site_root}/venv")
    if not old.is_dir() or old.is_symlink():
        return []
    aside = old.with_name("venv.before")
    if not app["requirements"] and not aside.exists():
        old.rename(aside)
        system.warn("There is no requirements.txt: only gunicorn is installed. The venv that was there is kept as venv.before")
        return []
    system.say("The venv in the folder is made anew: one from another machine does not run here")
    return ["--clear"]


def make_python(system, site, app, https):
    """The app's virtual environment, service and Apache config: its steps are PYTHON_STEPS, which the caller plans"""
    from harbor.sites.create import install_scripts
    venv = f"{site.site_root}/venv"
    packages = ["gunicorn", *(["uvicorn"] if app["asgi"] else [])]
    system.say(f"Found: {app['module']}:{app['object']} in {app['folder']}, an {'ASGI' if app['asgi'] else 'WSGI'} app"
               + (f", its packages in {app['requirements']}" if app["requirements"] else ""))
    reservation = allocate_port(system, site.name)
    try:
        site.port_http = str(reservation.port)
        system.step(PYTHON_STEPS[0])
        # As the site's user, never as root: the folder (a venv there, its requirements) is the site's to change, and a
        # package runs its own code as it is installed
        system.run("chown", "-R", "www-data:www-data", site.site_root)
        as_site = ["sudo", "-u", "www-data", "-H", "--"]
        system.run(*as_site, "python3", "-m", "venv", *clear_venv(system, site, app), venv)
        # No cache: the site's user has none of its own (its home, /var/www, is root's), and pip warned of it each time
        pip = [*as_site, f"{venv}/bin/pip", "install", "--no-cache-dir", "--disable-pip-version-check"]
        if app["requirements"]:
            system.run(*pip, "-r", app["requirements"])
        system.run(*pip, *packages)
        system.step(PYTHON_STEPS[1])
        site.doc_root = site.doc_root or f"{site.site_root}/wwwroot"
        for folder in (site.doc_root, f"/var/lib/vns-roots/{site.name}"):
            system.path(folder).mkdir(parents=True, exist_ok=True)
        # Its folder the site's, as Fix permissions leaves it (its wwwroot made first, so it is too): the service runs
        # as www-data
        system.run("chown", "-R", "www-data:www-data", site.site_root)
        # Scripts of its own stay root's, as the admin runs them as root
        scripts = system.path(f"{site.site_root}/scripts")
        if scripts.is_dir() and not scripts.is_symlink():
            system.run("chown", "-R", "root:root", str(scripts))
            system.run("chmod", "-R", "go-w", str(scripts))
        install_scripts(system, site, "service", "python")
        system.say("Create service")
        system.path(site.service_path).write_text(service_text(site, app))
        system.run("systemctl", "daemon-reload")
        system.run("systemctl", "enable", site.service_name)
        system.run("systemctl", "restart", site.service_name)
        install_apache_config(system, site, SITE_TEMPLATES / "python/apache.conf.tpl", certificate=https)
        system.run("systemctl", "status", site.service_name, "--no-pager", check=False)
    except CommandFailed as error:
        raise Stop(str(error)) from None
    finally:
        reservation.release()


# ---- back to HTML: a Python or C# site whose folder's root holds HTML pages again
CONVERTED = "/var/lib/harbor/converted"
LEFTOVERS = ("move", "delete")
# Kept in the folder whatever they hold: Harbor's own, and what a certificate is issued through
KEPT = {"scripts", ".well-known"}
# A folder of more files than this is not looked through: it is taken for the app's
STATIC_LIMIT = 5000


def pages(root):
    """The HTML pages in a site folder's root, by name"""
    return [name for name in root_files(root) if Path(name).suffix.lower() in (".html", ".htm")]


def static_only(folder):
    """A folder of static files alone (css/, images/), which an HTML site serves as it is"""
    count = 0
    for path in Path(folder).rglob("*"):
        count += 1
        if count > STATIC_LIMIT or path.is_symlink() or path.name.startswith("."):
            return False
        if path.is_file() and (path.suffix.lower() not in STATIC or path.name.lower() in NOT_STATIC):
            return False
    return True


def leftovers(root):
    """What the app left in the folder, by name: all but the static files in its root and its folders of static files"""
    root = Path(root)
    if not root.is_dir():
        return []
    static = set(root_files(root))
    found = []
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        if path.name in KEPT or path.name in static:
            continue
        if path.is_dir() and not path.is_symlink() and not path.name.startswith(".") and static_only(path):
            continue
        found.append(path.name)
    return found


def holds_app(root):
    """A Python app or a C# project or build still in the folder: then it is still that kind of site"""
    try:
        python = python_app(root)
    except ValueError:
        python = guessed_app(Path(root))
    return bool(python or csharp_in(root))


def html_convertible(root, config, service, environments=()):
    """A Python or C# site (a service of its own) whose folder's root holds HTML pages and no app any more (its app
    gone, only what it left: venv/, harbor.json, its data), and no environments: it can be made an HTML site again"""
    root = Path(root)
    return (Path(config).is_file() and Path(service).is_file() and root.is_dir() and not list(environments)
            and bool(pages(root)) and not holds_app(root))


def convert_to_html(system, name, rest="move"):
    """rest: what is done with what the app left in the folder (LEFTOVERS)"""
    from datetime import datetime
    import shutil
    from harbor.environments.settings import target_ids
    from harbor.sites import gate
    if rest not in LEFTOVERS:
        raise Stop("What the app left in the folder is moved out of it or deleted: move or delete.")
    try:
        name = normalize_site_name(name)
    except ValueError:
        raise Stop("Invalid site name. Use a DNS name containing only letters, numbers, dots and hyphens.") from None
    site = Site(name)
    root, config, service = system.path(site.site_root), system.path(site.config_path), system.path(site.service_path)
    if not html_convertible(root, config, service, target_ids(system, site.site_root)):
        if not service.is_file():
            raise Stop(f"{name} has no service: it is an HTML site already.")
        if list(target_ids(system, site.site_root)):
            raise Stop(f"{name} has environments: they are built from its project, so it stays what it is.")
        if holds_app(root):
            raise Stop(f"{name} still holds its app (a Python app, or a C# project or build): it stays what it is.")
        raise Stop(f"{name} has no HTML page (an index.html) in its folder's root to serve.")
    old = config.read_text()
    binding = next((line.split()[1] for line in old.splitlines() if line.split()[:1] == ["ServerName"] and len(line.split()) > 1), name).lower()
    https = bool(SSL_ON.search(old))
    aliases = server_aliases_from_config(old, binding, not https)
    gated = gate.gated(old)
    site.binding = binding
    site.doc_root = site.site_root
    left = leftovers(root)
    system.say(f"Its pages: {', '.join(pages(root))}")
    system.plan(["Stop and remove its service", "Move out what the app left" if rest == "move" else "Delete what the app left", "Set up Apache"])
    try:
        system.step("Stop and remove its service")
        system.run("systemctl", "disable", "--now", site.service_name, check=False)
        service.unlink()
        system.run("systemctl", "daemon-reload")
        # The empty root the service ran in, as Delete site removes it
        roots = system.path(f"/var/lib/vns-roots/{name}")
        if roots.is_dir() and not roots.is_symlink():
            shutil.rmtree(roots)
        system.step("Move out what the app left" if rest == "move" else "Delete what the app left")
        if not left:
            system.say("Nothing but its pages and their files in the folder.")
        elif rest == "move":
            # Not served, root's alone: the app's settings and its users' data may be in it
            target = system.path(f"{CONVERTED}/{name}/{datetime.now().strftime('%Y%m%d-%H%M%S')}")
            target.mkdir(parents=True, exist_ok=True)
            for folder in (system.path(CONVERTED), target.parent, target):
                folder.chmod(0o700)
            for item in left:
                shutil.move(str(root / item), str(target / item))
            system.say(f"Moved to {CONVERTED}/{name}/{target.name}: {', '.join(left)}")
        else:
            for item in left:
                path = root / item
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            system.say(f"Deleted: {', '.join(left)}")
        system.step("Set up Apache")
        # Apache serves it as www-data, which owns what it serves, as New site leaves an HTML site
        system.run("chown", "-R", "www-data:www-data", site.site_root)
        text = render(read_template(SITE_TEMPLATES / "html/apache.conf.tpl"), site)
        text = text if https else http_only(text)
        if aliases:
            text = replace_server_aliases(text, aliases)
        config.write_text(text)
        try:
            system.run("apache2ctl", "configtest")
        except CommandFailed:
            # Its old config back: a config Apache refuses would stop the next reload of every site
            config.write_text(old)
            raise
        system.run("systemctl", "reload", "apache2")
    except CommandFailed as error:
        raise Stop(str(error)) from None
    # Its scripts an HTML site's: the service's and the app's buttons go
    from harbor.state.migrate import SITE_SCRIPTS
    from harbor.state.store import read_json, site_state, write_json
    state = site_state(system, name)
    record = read_json(state / "site.json")
    if isinstance(record, dict):
        gone = {script for kind in ("service", "python", "csharp", "umbraco") for script in SITE_SCRIPTS[kind]}
        record["scripts"] = sorted((set(record.get("scripts", [])) - gone) | set(SITE_SCRIPTS["common"]))
        write_json(state / "site.json", record)
    if gated:
        # Kept to its Blocking rules, as it was
        gate.apply(system, name)
    system.say(f"{name} is an HTML site now: {'https' if https else 'http'}://{binding}/" + (f" (aliases: {' '.join(aliases)})" if aliases else ""))
