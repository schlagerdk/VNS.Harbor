"""Repair application content permissions without following symbolic links."""
import json
import os
from pathlib import Path
import pwd
import grp
import re
import stat


def admin_data(folder):
    """The admin site's app folder: its login (config.json), with the admin's code beside it (VNS 1.x) or not (Harbor)"""
    if (Path(folder) / "manage.py").exists() and (Path(folder) / "config.json").exists():
        return True
    try:
        config = json.loads((Path(folder) / "config.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(config, dict) and bool(config.get("secret_key"))


def content_folder(root, service, web_root=Path("/var/www")):
    """The folder a site's content is in: its service's WorkingDirectory inside the site, else the site's folder"""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Site folder is missing or is a symbolic link")
    root = root.resolve()
    web_root = web_root.resolve()
    if root == web_root or not root.is_relative_to(web_root):
        raise ValueError("Expected a site folder inside /var/www")
    if admin_data(root / "app"):
        raise ValueError("Admin site permissions must remain root-owned")
    target = root
    if service.is_file():
        text = service.read_text()
        match = re.search(r"^WorkingDirectory=(.+)$", text, re.M)
        if not match:
            raise ValueError("Service WorkingDirectory is missing")
        target = Path(match.group(1).strip().strip('"'))
        if not target.is_absolute() or target.is_symlink():
            raise ValueError("Invalid service WorkingDirectory")
        target = target.resolve(strict=True)
        if not target.is_relative_to(root):
            raise ValueError("Service WorkingDirectory is outside the site")
        if admin_data(target):
            raise ValueError("Admin site permissions must remain root-owned")
        # A Python site (its venv's gunicorn) is its whole folder, not only the folder it runs from: its wwwroot, and
        # what it keeps beside its app (dl.502.dk's upload/ had a folder of root's that was never looked at)
        if re.search(r"(?m)^ExecStart=\S*/venv/bin/", text):
            target = root
    # No service: an HTML site, its whole folder its content, also one holding an app it is not converted to yet
    # (harbor site convert-kind): dl.502.dk could not be told, and showed Fix permissions with nothing to fix
    if not target.is_dir():
        raise ValueError("Content folder is not a directory")
    return target


def entries(target):
    """What fixing touches: the folder and everything under it, but scripts, .git, venv, .env, vns-harbor.json and
    symbolic links"""
    yield target

    def walk_error(error):
        raise error

    for directory, folders, files in os.walk(target, followlinks=False, onerror=walk_error):
        folders[:] = [name for name in folders if name not in ("scripts", ".git", "venv")
                      and not (Path(directory) / name).is_symlink()]
        for name in folders + files:
            # vns-harbor.json stays root:www-data, as Harbor writes it: the site reads its key, and cannot change it
            if name in ("scripts", ".git", ".env", "vns-harbor.json") or name.startswith(".env."):
                continue
            yield Path(directory) / name


# A C# site's project (the .csproj, its code, its wwwroot) is www-data's too, so it can be changed as the site's files
# are (a Samba share as www-data, the browser, SFTP), never root's alone. Not these: the build's output (obj, bin: the
# build user's), Harbor's own (scripts, .vns-publish), .git, venv, and what is left out of the content folder too
PROJECT_LEFT_OUT = {"obj", "bin", "scripts", ".vns-publish", ".git", "venv"}


def project_entries(root, content):
    """The project's folder and what is in it, when the site has a project (a .csproj in its folder): without the
    content folder (fixed as content) and what PROJECT_LEFT_OUT names. Nothing when the content folder is the site's
    own folder: then it is all content."""
    root = Path(root).resolve()
    projects = [path for path in root.glob("*.csproj") if path.is_file() and not path.is_symlink()]
    if content == root or not projects:
        return
    # The publish folders of its other environments here (left out of its build), and any folder with a build in it:
    # each the content of a site of its own, never the project's
    builds = {name for project in projects for name in re.findall(r"""\bRemove\s*=\s*["']([^"'/\\*]+)[/\\]\*\*["']""", project.read_text(errors="replace"))}
    builds.update(path.name for path in root.iterdir() if path.is_dir() and not path.is_symlink() and any(path.glob("*.runtimeconfig.json")))
    yield root

    def walk_error(error):
        raise error

    for directory, folders, files in os.walk(root, followlinks=False, onerror=walk_error):
        here = Path(directory)
        folders[:] = [name for name in folders if name not in PROJECT_LEFT_OUT and not (here / name).is_symlink()
                      and (here / name) != content and not (here == root and name in builds)]
        for name in folders + files:
            if name in (".env", "vns-harbor.json") or name.startswith(".env."):
                continue
            yield here / name


def fix_mode(path, mode):
    """A mode set on the file itself, never through a symbolic link put in its place since it was looked at (the folder
    is www-data's, and this runs as root)"""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        if not (stat.S_ISDIR(os.fstat(fd).st_mode) or stat.S_ISREG(os.fstat(fd).st_mode)):
            return False
        os.fchmod(fd, mode)
        return True
    finally:
        os.close(fd)


def needs_fixing(root, service, uid, gid, web_root=Path("/var/www")):
    """The first entry fixing would change in a way that matters: not owned by www-data, or one www-data cannot read
    (a folder it cannot enter). None when there is none. A file's mode alone (644 where fixing sets 640) or its group is
    not counted: every publish leaves those, and they do the site no harm."""
    content = content_folder(root, service, web_root)
    for path in entries(content):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            continue
        # Its group is left out: a site's folder may be its builds' (vns-build), which does www-data no harm
        if info.st_uid != uid:
            return str(path)
        if not info.st_mode & stat.S_IRUSR or (stat.S_ISDIR(info.st_mode) and not info.st_mode & stat.S_IXUSR):
            return str(path)
    # The project: only who owns it (its modes are the build's to read, and stay)
    for path in project_entries(root, content):
        info = path.lstat()
        if not stat.S_ISLNK(info.st_mode) and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)) and info.st_uid != uid:
            return str(path)
    return None


def repair(root, service, uid, gid, web_root=Path("/var/www")):
    target = content_folder(root, service, web_root)
    changed = 0

    def update(path):
        nonlocal changed
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            return
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            return
        mode = 0o750 if stat.S_ISDIR(info.st_mode) or info.st_mode & 0o111 else 0o640
        os.chown(path, uid, gid, follow_symlinks=False)
        fix_mode(path, mode)
        changed += 1

    for path in entries(target):
        update(path)
    # The project www-data's, its group and modes kept (the build user reads it by them), but its owner may always
    # read and write it
    project = 0
    for path in project_entries(root, target):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            continue
        if info.st_uid != uid:
            os.chown(path, uid, -1, follow_symlinks=False)
            project += 1
        wanted = info.st_mode & 0o7777 | stat.S_IRUSR | stat.S_IWUSR | (stat.S_IXUSR if stat.S_ISDIR(info.st_mode) else 0)
        if wanted != info.st_mode & 0o7777:
            fix_mode(path, wanted)
    print("Permissions fixed on %s (%d entries%s). No service restart required." % (
        target, changed, f"; the project's {project} given to www-data" if project else ""))


if __name__ == "__main__":
    # Sent to another server (python3 -), the names come with it (harbor.core.names.standalone)
    if "normalize_site_name" not in globals():
        from domain_names import normalize_site_name, service_name

    site = os.environ["SITE"]
    normalize_site_name(site)
    arguments = (Path(os.environ["ROOT"]), Path("/etc/systemd/system") / (service_name(site) + ".service"),
                 pwd.getpwnam("www-data").pw_uid, grp.getgrnam("www-data").gr_gid)
    if os.environ.get("CHECK") == "1":
        # Only whether fixing is needed, as JSON: nothing is changed
        try:
            found = needs_fixing(*arguments)
            print(json.dumps({"needed": found is not None, "example": found or ""}))
        except (OSError, ValueError) as exc:
            # Told, not unknown: Fix permissions would refuse it the same (the admin site's own): no button
            print(json.dumps({"needed": None, "error": str(exc), "refused": True}))
    else:
        repair(*arguments)
