"""Restricted backup-file operations, also run on Linux over SSH.

Each database has one primary backup, <name>.bak (PostgreSQL's <name>.dump), always the newest. Since 1.0.188 a copy of
each backup is also kept in history/<name>/<time>.bak, and the copies are thinned as Proxmox keeps its backups: the last
few, and the newest of each hour, day, week, month and year back to as many as are kept of each (history/keep.json, set
per server in the admin)."""
from datetime import datetime
import json
import os
from pathlib import Path
import pwd
import shutil
import stat
import sys

HISTORY = "history"
KEEP_FILE = "keep.json"
# What is kept, in Proxmox's order and with its words; until rules are set only the newest copy (1.0.199: Proxmox's own
# values before, last 3, daily 7, weekly 4, monthly 6, yearly 2)
KEEP = ("last", "hourly", "daily", "weekly", "monthly", "yearly")
DEFAULT_KEEP = {"last": 1, "hourly": 0, "daily": 0, "weekly": 0, "monthly": 0, "yearly": 0}
MOST = 1000
# A copy's name: the time its backup was finished, the server's time
STAMP = "%Y-%m-%d_%H%M%S"
KINDS = (".bak", ".dump")
# The period each rule keeps the newest backup of (a week as ISO counts it, as Proxmox does)
PERIODS = {"hourly": "%Y-%m-%d %H", "daily": "%Y-%m-%d", "weekly": "%G-%V", "monthly": "%Y-%m", "yearly": "%Y"}


def in_folder(path, root):
    """A file in the backup folder itself, or a copy in its history (history/<name>/<time>.bak)"""
    parent = path.parent.resolve(strict=True)
    return parent == root or (parent.parent.parent == root and parent.parent.name == HISTORY)


def operate(data):
    if data["operation"] in ("prepare_read", "prepare_write"):
        return prepare_permissions(data)
    if data["operation"] == "archive":
        return archive(data)
    if data["operation"] == "history":
        return history(data)
    if data["operation"] == "keep":
        return keep(data)
    root = Path(data["directory"]).resolve(strict=True)
    checked = {}
    for filename, identity in data["files"].items():
        path = Path(filename)
        if not path.is_absolute() or path.suffix.casefold() != ".bak" or not in_folder(path, root):
            raise ValueError("Backup deletion is restricted to .bak files in the backup directory")
        try:
            info = path.lstat()
        except FileNotFoundError:
            if data["operation"] == "inspect" and data.get("skip_missing"):
                print("Backup file no longer exists; skipping: " + filename, file=sys.stderr)
                continue
            raise
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Backup is not a regular file (symlinks are not allowed)")
        current = [info.st_dev, info.st_ino]
        if data["operation"] == "delete" and list(identity) != current:
            raise ValueError("Backup file changed before deletion")
        checked[str(path)] = current
    if data["operation"] == "delete":
        for filename, identity in checked.items():
            path = Path(filename)
            descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or [info.st_dev, info.st_ino] != identity:
                    raise ValueError("Backup file changed before deletion")
                os.unlink(path.name, dir_fd=descriptor)
            finally:
                os.close(descriptor)
            # A database's history folder goes with its last copy
            if path.parent.resolve() != root:
                try:
                    path.parent.rmdir()
                except OSError:
                    pass
    elif data["operation"] != "inspect":
        raise ValueError("Unknown backup file operation")
    return checked


def prepare_permissions(data):
    directory = Path(data["directory"])
    if not directory.is_absolute() or directory.is_symlink():
        raise ValueError("Backup directory must be an absolute non-symlink path")
    if data["operation"] == "prepare_write":
        directory.mkdir(parents=True, exist_ok=True)
    root = directory.resolve(strict=True)
    for filename in data["files"]:
        path = Path(filename)
        if not path.is_absolute() or path.suffix.casefold() != ".bak" or not in_folder(path, root):
            raise ValueError("Permission changes are restricted to .bak files in the backup directory")
    account = pwd.getpwnam("mssql")
    checked = {}
    for folder in [root] + sorted({Path(filename).parent.resolve() for filename in data["files"]} - {root}):
        # A copy in the history: its folders SQL Server's too, as the backup folder is
        for each in ([folder.parent, folder] if folder != root else [folder]):
            descriptor = os.open(each, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fchown(descriptor, account.pw_uid, account.pw_gid)
                os.fchmod(descriptor, 0o750)
            finally:
                os.close(descriptor)
    for filename in data["files"]:
        path = Path(filename)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                file = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
            except FileNotFoundError:
                if data["operation"] == "prepare_write":
                    continue
                raise
            try:
                info = os.fstat(file)
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("Backup is not a regular file")
                os.fchown(file, account.pw_uid, account.pw_gid)
                os.fchmod(file, 0o640)
                checked[filename] = [info.st_dev, info.st_ino]
            finally:
                os.close(file)
        finally:
            os.close(descriptor)
    return checked


# ---- the history: a copy of each backup, thinned as Proxmox keeps its backups
def checked_keep(value):
    """What is kept, each a whole number 0 to MOST: the ones not given as Proxmox keeps them"""
    if not isinstance(value, dict) or set(value) - set(KEEP):
        raise ValueError("Keep is last, hourly, daily, weekly, monthly and yearly")
    found = dict(DEFAULT_KEEP)
    for key, number in value.items():
        if type(number) is not int or not 0 <= number <= MOST:
            raise ValueError(f"Keep {key} is a whole number from 0 to {MOST}")
        found[key] = number
    return found


def read_keep(root):
    """The folder's rules, the newest copy only until some are set (or when the file cannot be read)"""
    try:
        return checked_keep(json.loads((root / HISTORY / KEEP_FILE).read_text()))
    except (OSError, ValueError, TypeError):
        return dict(DEFAULT_KEEP)


def kept(times, rules):
    """The times kept of those given, as Proxmox's prune does: last keeps the newest few; then each rule in turn the
    newest of each of its periods, up to as many periods as it keeps, a period one already kept counting as one. None
    kept by any rule (every one 0) keeps them all."""
    if not any(rules.get(key) for key in KEEP):
        return set(times)
    ordered = sorted(set(times), reverse=True)
    marks = {}
    for key in KEEP:
        count = rules.get(key) or 0
        if not count:
            continue
        period = (lambda when: when) if key == "last" else (lambda when, form=PERIODS[key]: when.strftime(form))
        already = {period(when) for when in ordered if marks.get(when)}
        chosen = set()
        for when in ordered:
            if when in marks:
                continue
            slot = period(when)
            if slot in already:
                continue
            if slot not in chosen:
                if len(chosen) >= count:
                    break
                chosen.add(slot)
                marks[when] = True
            else:
                marks[when] = False
    return {when for when, keep in marks.items() if keep}


def copy_time(path):
    try:
        return datetime.strptime(path.stem, STAMP)
    except ValueError:
        return None


def copies(folder):
    """A database's copies in the history, by the time each was made: other files there are left as they are"""
    found = {}
    for path in folder.iterdir():
        when = copy_time(path)
        if when and path.suffix.casefold() in KINDS and path.is_file() and not path.is_symlink():
            found[when] = path
    return found


def prune(folder, rules):
    """The copies the rules no longer keep, deleted: returns their paths"""
    found = copies(folder)
    keep = kept(found, rules)
    gone = []
    for when, path in sorted(found.items()):
        if when not in keep:
            path.unlink()
            gone.append(str(path))
    return gone


def same_owner(path, like):
    """Owned and readable as like is (the backup folder or its backup): SQL Server's or PostgreSQL's, as there"""
    info = like.stat()
    try:
        os.chown(path, info.st_uid, info.st_gid)
    except PermissionError:
        pass
    os.chmod(path, stat.S_IMODE(info.st_mode))


def archive(data):
    """A copy of each primary backup given in the history, then each database's copies thinned by the folder's rules
    (or those given). A copy already there (the same time) is not made again, and one that the disk has no room for is
    not made: it is said, and the backup itself is not touched."""
    root = Path(data["directory"]).resolve(strict=True)
    rules = checked_keep(data["keep"]) if data.get("keep") is not None else read_keep(root)
    made, removed, said = [], [], []
    for filename in data["files"]:
        primary = Path(filename)
        if not primary.is_absolute() or primary.suffix.casefold() not in KINDS or primary.parent.resolve(strict=True) != root:
            raise ValueError("Only a backup in the backup directory is kept in its history")
        if not primary.is_file() or primary.is_symlink():
            said.append(f"No backup to keep a copy of: {primary.name}")
            continue
        name = primary.name[:-len(primary.suffix)]
        if name in ("", ".", "..") or "/" in name:
            raise ValueError("A backup's name cannot be a folder's")
        history_folder = root / HISTORY
        folder = history_folder / name
        for each in (history_folder, folder):
            if each.is_symlink():
                raise ValueError("The backup history must not be a symbolic link")
            if not each.is_dir():
                each.mkdir()
                same_owner(each, root)
        info = primary.stat()
        when = datetime.fromtimestamp(info.st_mtime).replace(microsecond=0)
        target = folder / (when.strftime(STAMP) + primary.suffix)
        if not target.exists():
            if shutil.disk_usage(root).free < info.st_size * 1.1:
                said.append(f"No copy of {primary.name} kept in the history: the disk has no room for it")
            else:
                part = folder / ("." + target.name + ".part")
                try:
                    shutil.copyfile(primary, part)
                    same_owner(part, primary)
                    os.utime(part, (info.st_atime, info.st_mtime))
                    os.replace(part, target)
                finally:
                    part.unlink(missing_ok=True)
                made.append(str(target))
        removed += prune(folder, rules)
    return {"made": made, "removed": removed, "said": said, "keep": rules}


def history(data):
    """The copies in the history, newest first: the database (its folder's name), when, how big, whether it is the copy
    of the primary backup there now, and the folder's rules"""
    root = Path(data["directory"]).resolve(strict=True)
    found = []
    history_folder = root / HISTORY
    if history_folder.is_dir() and not history_folder.is_symlink():
        for folder in sorted(history_folder.iterdir()):
            if not folder.is_dir() or folder.is_symlink():
                continue
            # The primary backup's own copy: made of it, so its time is the primary's
            primaries = {datetime.fromtimestamp((root / (folder.name + kind)).stat().st_mtime).replace(microsecond=0)
                         for kind in KINDS if (root / (folder.name + kind)).is_file()}
            for when, path in copies(folder).items():
                found.append({"path": str(path), "database": folder.name, "finished": when.strftime("%Y-%m-%dT%H:%M:%S"),
                              "bytes": path.stat().st_size, "primary": when in primaries})
    found.sort(key=lambda item: item["finished"], reverse=True)
    return {"copies": found, "keep": read_keep(root)}


def keep(data):
    """The folder's rules: those given saved (history/keep.json) and every database's copies thinned by them at once,
    and the ones in force returned with the copies deleted"""
    root = Path(data["directory"]).resolve(strict=True)
    if data.get("keep") is None:
        return {"keep": read_keep(root), "removed": []}
    rules = checked_keep(data["keep"])
    folder = root / HISTORY
    if folder.is_symlink():
        raise ValueError("The backup history must not be a symbolic link")
    if not folder.is_dir():
        folder.mkdir()
        same_owner(folder, root)
    part = folder / ("." + KEEP_FILE + ".part")
    part.write_text(json.dumps(rules, indent=2) + "\n")
    os.replace(part, folder / KEEP_FILE)
    removed = []
    for each in sorted(folder.iterdir()):
        if each.is_dir() and not each.is_symlink():
            removed += prune(each, rules)
    return {"keep": rules, "removed": removed}


if __name__ == "__main__":
    try:
        if sys.platform != "linux":
            raise ValueError("Remote backup file access requires a Linux server")
        print(json.dumps(operate(json.load(sys.stdin))))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("Backup file operation failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
