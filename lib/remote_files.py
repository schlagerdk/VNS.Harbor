"""File operations confined to one remote production directory; run over SSH. With SERVER_ROOT=1 the whole server's,
from / (the header's Files on a server in Servers), as its own Files are: folders behind links opened, none searched."""
import base64
import json
import os
import grp
import pwd
import stat
from pathlib import Path
import shutil
import sys


def file_metadata(info):
    try:
        owner = pwd.getpwuid(info.st_uid).pw_name
    except KeyError:
        owner = str(info.st_uid)
    try:
        group = grp.getgrgid(info.st_gid).gr_name
    except KeyError:
        group = str(info.st_gid)
    return {"permissions": stat.filemode(info.st_mode), "owner": owner, "group": group,
            "uid": info.st_uid, "gid": info.st_gid}


def editable_file(path, size):
    if size > 2 * 1024 * 1024 or path.suffix.lower() in (
            ".dll", ".exe", ".pdb", ".so", ".dylib", ".zip", ".gz", ".7z",
            ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".pdf", ".woff", ".woff2", ".ttf"):
        return False
    with path.open("rb") as stream:
        sample = stream.read(8192)
    return b"\0" not in sample


# Pictures and PDFs the admin shows in a window of its own (its PREVIEW_KINDS): a folder holding them is worth showing
PREVIEWABLE = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".ico", ".pdf")


# What a SQLite file is named (.bak: one set aside by a conversion): only these are looked into for it
SQLITE_NAMES = (".db", ".db3", ".sqlite", ".sqlite3", ".bak")


def sqlite_file(path):
    """Whether a file is a SQLite database, opened in the admin's editor (lib/sqlite_editor.py): by its name and what it
    starts with. An empty one is a database with nothing in it yet (not an empty .bak)"""
    ending = os.path.splitext(path)[1].lower()
    if ending not in SQLITE_NAMES or os.path.islink(path) or not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as stream:
            start = stream.read(16)
    except OSError:
        return False
    return start == b"SQLite format 3\0" or not start and ending != ".bak"


def contains_editable_files(path):
    pending = [path]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False) and (
                        os.path.splitext(entry.name)[1].lower() in PREVIEWABLE
                        or editable_file(Path(entry.path), entry.stat(follow_symlinks=False).st_size)
                        or sqlite_file(entry.path)):
                    return True
    return False


def handle(root, data, server=False):
    action = data["action"]
    relative = data.get("path", "")
    # A whole server's path may be given from / (as its Files show it)
    path = root / (relative.lstrip("/") if server else relative)
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError("Path outside the remote site")
    if action in ("delete", "rename") and resolved == root:
        raise ValueError("The filesystem root cannot be changed." if server else "Use Delete production site to remove the site")
    if action == "list":
        items = []
        for entry in path.iterdir():
            info = entry.lstat()
            try:
                is_dir = entry.is_dir() and (server or not entry.is_symlink())
                editable = not is_dir and not entry.is_symlink() and entry.is_file() and editable_file(entry, info.st_size)
                # A whole server's folders are not searched for something to edit (from / that is every file)
                has_editable_files = (server or contains_editable_files(entry)) if is_dir else False
            except OSError:
                if not server:
                    raise
                is_dir, editable, has_editable_files = False, False, False
            items.append({"name": entry.name, "dir": is_dir, "size": 0 if is_dir else info.st_size,
                          "modified": int(info.st_mtime), "editable": editable,
                          "has_editable_files": has_editable_files, "sqlite": not is_dir and sqlite_file(str(entry)),
                          **file_metadata(info)})
        # A server's path as its own Files say it: from /, without a / first
        shown = os.path.normpath("/" + relative).strip("/") if server else relative
        return {"path": shown, "items": sorted(items, key=lambda item: (item["name"].lower(), item["name"]))}
    if action in ("read", "download"):
        if action == "read" and path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError("The file is too large to edit here. Download it instead.")
        content = path.read_bytes()
        if action == "download":
            return {"content": base64.b64encode(content).decode("ascii")}
        if b"\0" in content:
            raise ValueError("Binary file. Download it instead.")
        return {"content": content.decode("utf-8", errors="replace")}
    if action in ("mkdir", "newfile", "rename"):
        name = data.get("name", "")
        if not name or name in (".", "..") or "/" in name or "\0" in name:
            raise ValueError("Invalid name")
        target = (path.parent if action == "rename" else path) / name
        if target.exists() or target.is_symlink():
            raise ValueError("It already exists")
        if action == "rename":
            path.rename(target)
        else:
            if action == "mkdir":
                target.mkdir()
            else:
                target.touch(exist_ok=False)
            parent = path.stat()
            os.chown(target, parent.st_uid, parent.st_gid)
    elif action == "save":
        existed = path.exists()
        path.write_text(data["content"], encoding="utf-8")
        if not existed:
            parent = path.parent.stat()
            os.chown(path, parent.st_uid, parent.st_gid)
    elif action == "upload":
        for upload in data["files"]:
            name = upload["name"]
            if not name or name in (".", "..") or "/" in name or "\0" in name:
                raise ValueError("Invalid filename")
            target = path / name
            if not target.resolve().is_relative_to(root):
                raise ValueError("Path outside the remote site")
            existed = target.exists()
            target.write_bytes(base64.b64decode(upload["content"], validate=True))
            if not existed:
                parent = path.stat()
                os.chown(target, parent.st_uid, parent.st_gid)
        return {"ok": True, "count": len(data["files"])}
    elif action == "delete":
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
        else:
            raise ValueError("Not found")
    else:
        raise ValueError("Unknown file action")
    return {"ok": True}


if __name__ == "__main__":
    try:
        server = os.environ.get("SERVER_ROOT") == "1"
        root = Path("/") if server else Path("/var/www", os.environ["SITE"])
        if root.is_symlink() or root.resolve() != root:
            raise ValueError("The remote site root must not be a symbolic link")
        result = handle(root, json.load(sys.stdin), server=server)
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(1)
    print(json.dumps(result))
