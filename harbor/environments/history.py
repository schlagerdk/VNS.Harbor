"""What has been synced between a site and its environments, and whether a site has changed since: the dashboard in
Umbraco shows when each kind was last synced, and what has not been sent yet.

  /var/lib/harbor/sites/<site>/sync-history.json   the newest syncs first: when, who, from where to where, what, and
                                                   a fingerprint of each kind as it was sent
  /var/lib/harbor/sites/<site>/sync-files/<id>.json   the files one of them changed on its destination, as What differs
                                                   lists them: apart, as the history is read for every status

A fingerprint covers what a sync of that kind takes from its source, as harbor/environments/sync.py does:
  settings  uSync's settings folders and usync.config in each uSync version folder, Views, wwwroot/css, wwwroot/scripts
  content   uSync's Content and Dictionary
  media     uSync's Media, and the files in wwwroot/media (by name, size and time: they are never rewritten)
The uSync files and the code are fingerprinted by their contents: uSync writes them again when a site starts, with the
same contents. A site has changes not synced to an environment when its fingerprint differs from the one sent there
last. That is only known for a site whose files are on this server: the main site, and environments in a folder here.
"""
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import uuid

from harbor.state.store import read_json, write_json

KINDS = ("settings", "content", "media")
KEEP = 200
# The most files kept of one sync (its count is of them all)
FILES_KEPT = 2000
FILES_ID = re.compile(r"[0-9a-f]{12}")
SETTINGS_FOLDERS = ("ContentTypes", "DataTypes", "Languages", "MediaTypes", "MemberTypes", "RelationTypes", "Templates")
CODE_FOLDERS = ("Views", "wwwroot/css", "wwwroot/scripts")
VERSION = re.compile(r"v[0-9]+|Root")


def path(system, site):
    from harbor.environments.settings import STATE
    return system.path(f"{STATE}/{site}/sync-history.json")


def entries(system, site):
    """The syncs of a site, newest first"""
    found = read_json(path(system, site))
    return [entry for entry in found if isinstance(entry, dict)] if isinstance(found, list) else []


def kinds_of(data):
    """The kinds a sync takes: settings, or the data it was given (content, media)"""
    return [kind for kind in (data or "").split(",") if kind in ("content", "media")] or ["settings"]


def files_folder(system, site):
    return path(system, site).parent / "sync-files"


def files_of(system, site, here, sync_id, kinds=None):
    """The files a sync changed on its destination ([{path, state, kind, name, type}], and by: who had made each
    change, where that was known), for a site it went from or to;
    None when there is no such sync (of one of the kinds, when given), or it kept none"""
    if not FILES_ID.fullmatch(sync_id or ""):
        return None
    if not any(entry.get("files") == sync_id and here in (entry.get("from"), entry.get("to")) and (not kinds or set(entry.get("kinds", [])) & set(kinds))
               for entry in entries(system, site)):
        return None
    found = read_json(files_folder(system, site) / f"{sync_id}.json")
    return found if isinstance(found, list) else None


def _keep_files(system, site, files):
    """The files of a sync written by themselves. Their id"""
    sync_id = uuid.uuid4().hex[:12]
    write_json(files_folder(system, site) / f"{sync_id}.json",
               [{**{key: item.get(key, "") for key in ("path", "state", "kind", "name", "type")}, **({"by": item["by"]} if item.get("by") else {})}
                for item in files[:FILES_KEPT]])
    return sync_id


def _drop_files(system, site, kept):
    """The files of syncs no longer in the history go with them"""
    mine = {item.get("files") for item in kept}
    for old in files_folder(system, site).glob("*.json"):
        if old.stem not in mine:
            old.unlink(missing_ok=True)


def clear(system, site, here, kinds):
    """The syncs of these kinds from or to a site gone from its history, with their files. How many. Each is kept as
    cleared, unseen: when an environment was last synced, and whether something has changed since, is told by it"""
    found, count = entries(system, site), 0
    for entry in found:
        if entry.get("cleared") or here not in (entry.get("from"), entry.get("to")) or not set(entry.get("kinds", [])) & set(kinds):
            continue
        entry["cleared"] = True
        entry.pop("files", None)
        entry.pop("count", None)
        count += 1
    if count:
        write_json(path(system, site), found)
        _drop_files(system, site, found)
    return count


def record(system, site, source, destination, kinds, ok, prints, who="", files=None):
    """One sync to one destination, kept with what was sent; files: what it changed there (compare.differences, from just
    before it), None when that is not known"""
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "from": source, "to": destination,
             "kinds": list(kinds), "ok": bool(ok), "who": who or os.environ.get("HARBOR_SYNC_WHO", "")}
    # A Harbor user by id as well: the admin names them as they are named now
    if os.environ.get("HARBOR_SYNC_WHO_ID") and not who:
        entry["who_id"] = os.environ["HARBOR_SYNC_WHO_ID"]
    if ok:
        entry["fingerprints"] = {kind: prints.get(kind) for kind in kinds if prints.get(kind)}
    # The sync itself has worked or not: a history that cannot be written is told, never a failed sync
    try:
        target = path(system, site)
        target.parent.mkdir(parents=True, exist_ok=True)
        if ok and files is not None:
            entry["count"] = len(files)
            if files:
                entry["files"] = _keep_files(system, site, files)
        kept = [entry, *entries(system, site)][:KEEP]
        write_json(target, kept)
        _drop_files(system, site, kept)
    except OSError as error:
        system.say(f"The sync was not written in Harbor's sync history: {error}")
    return entry


def _files(folder):
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted(item for item in folder.rglob("*") if item.is_file() and not item.is_symlink())


def fingerprint(source, kind):
    """What a sync of this kind would take from source, in one value"""
    source = Path(source)
    by_contents, by_size = [], []
    usync = source / "uSync"
    for version in sorted(item.name for item in usync.iterdir() if item.is_dir()) if usync.is_dir() else []:
        if not VERSION.fullmatch(version):
            continue
        folders = {"settings": SETTINGS_FOLDERS, "content": ("Content", "Dictionary"), "media": ("Media",)}[kind]
        for name in folders:
            by_contents += _files(usync / version / name)
        if kind == "settings" and (usync / version / "usync.config").is_file():
            by_contents.append(usync / version / "usync.config")
    if kind == "settings":
        for name in CODE_FOLDERS:
            by_contents += _files(source / name)
    if kind == "media":
        by_size = _files(source / "wwwroot/media")
    digest = hashlib.sha256()
    for item in sorted(by_contents):
        digest.update(str(item.relative_to(source)).encode() + b"\0")
        try:
            digest.update(hashlib.sha256(item.read_bytes()).digest())
        except OSError:
            continue
    for item in sorted(by_size):
        try:
            stat = item.stat()
        except OSError:
            continue
        digest.update(f"{item.relative_to(source)}\0{stat.st_size}\0{stat.st_mtime_ns}\0".encode())
    return digest.hexdigest()


def fingerprints(source, kinds=KINDS):
    return {kind: fingerprint(source, kind) for kind in kinds}


def local_folder(system, site, site_id):
    """Where a site's files are on this server, or "" when they are elsewhere (another server, Windows)"""
    from harbor.environments import settings
    from harbor.environments.sync import Sync
    if site_id == "main":
        return Sync(system, site, "", False).main_folder()
    try:
        environment = settings.load(system, site.site_root, site_id)
    except settings.SettingsError:
        return ""
    return environment.root if environment.LOCAL_PATH and not environment.windows else ""


def settings_behind(system, site, destination, main_prints=None, source="main", kinds=("content", "media")):
    """Why data from source may not go to destination before the settings (harbor env data-sync, and the sync buttons
    in the admin and the dashboard), or "": when the main site's settings have changed since they were synced there,
    and the content or media that changed on source uses some of them (harbor/environments/dependencies.py). Changed
    settings that no changed content uses do not hold the data back. site is the Site; the caller checks first that
    the destination may receive settings at all."""
    from harbor.environments import dependencies
    from harbor.environments.sync import display_name
    main_folder = local_folder(system, site, "main")
    if main_prints is None:
        main_prints = {"settings": fingerprint(system.path(main_folder), "settings")} if main_folder and system.path(main_folder).is_dir() else {}
    found = between(system, site.name, "main", destination, ["settings"], main_prints)["settings"]
    if found["changed"] is False:
        return ""
    main_name, destination_name = display_name(system, site, "main"), display_name(system, site, destination)
    if found["changed"] is None:
        # Never synced there as far as Harbor knows, or only failed: one settings sync makes it known
        return f"Settings have not been synced from {main_name} to {destination_name} yet"
    # The settings have changed: only what the changed content and media use holds the data back
    data_folder = local_folder(system, site, source)
    if main_folder and data_folder and system.path(main_folder).is_dir() and system.path(data_folder).is_dir():
        data_sent = {}
        for kind in kinds:
            data_sent.update(dependencies.sent(system, site.name, source, destination, kind) or {})
        why = dependencies.reasons(system.path(main_folder), system.path(data_folder),
                                   dependencies.sent(system, site.name, "main", destination, "settings"), data_sent, list(kinds), destination_name)
        if why is not None:
            return "; ".join(why[:2]) + (f" (and {len(why) - 2} more)" if len(why) > 2 else "")
    return f"{main_name} has settings that are not synced to {destination_name}"


def between(system, site, source, destination, kinds, now=None):
    """For each kind: the last sync from source to destination ({time, ok, who}), and whether source has changed
    since the last one that worked (True, False, or None when that is not known: never synced, or not on this server)"""
    found = {}
    history = [entry for entry in entries(system, site) if entry.get("from") == source and entry.get("to") == destination]
    for kind in kinds:
        last = next((entry for entry in history if kind in entry.get("kinds", [])), None)
        sent = next((entry for entry in history if kind in entry.get("kinds", []) and entry.get("ok")), None)
        current = (now or {}).get(kind)
        sent_print = (sent or {}).get("fingerprints", {}).get(kind)
        found[kind] = {"last": {key: last.get(key) for key in ("time", "ok", "who", "who_id") if key in last} if last else None,
                       "changed": (current != sent_print) if current and sent_print else None}
    return found
