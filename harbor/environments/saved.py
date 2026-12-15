"""Who last changed each item of a site in Umbraco's backoffice (a page, a media item, a document type, a data type …):
uSync's files do not say it, so the VNS.Harbor package tells Harbor (the admin's saved-items), and What differs shows it.

  /var/lib/harbor/sites/<site>/saved-items.json   {environment: {id: {who, at, what, kind}}}

An id is the item's key (as uSync's file of it has), "language:da-dk" for a language (uSync gives it a key of its own),
or "file:wwwroot/media/…" for a media item's file. what is saved, published, unpublished, moved or deleted; kind is the
kind of sync that takes it (settings, content, media). A sync takes the names along (synced): what the destination has
from then on is what they made on the source.
"""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from harbor.state.store import read_json, write_json

WHATS = ("saved", "published", "unpublished", "moved", "deleted")
KINDS = ("settings", "content", "media")
ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|language:[a-z0-9-]{1,40}")
MEDIA_FILE = re.compile(r"/media/[^\0\r\n]{1,400}")
# The root element of a uSync file: its key and alias are its first attributes
ROOT = re.compile(r"<(\w+)\s+Key=\"([0-9A-Fa-f-]{36})\"(?:\s+Alias=\"([^\"]*)\")?")
LIB = Path(__file__).resolve().parents[2] / "lib"
# The most kept for an environment: the oldest go first
KEEP = 20000


def path(system, site):
	from harbor.environments.settings import STATE
	return system.path(f"{STATE}/{site}/saved-items.json")


@contextmanager
def _changing(system, site):
	"""The site's records to change, written when done: the admin and a sync (a process of its own) one at a time"""
	target = path(system, site)
	target.parent.mkdir(parents=True, exist_ok=True)
	with open(target.with_suffix(".lock"), "w", encoding="utf-8") as lock:
		fcntl.flock(lock, fcntl.LOCK_EX)
		found = read_json(target)
		found = found if isinstance(found, dict) else {}
		yield found
		write_json(target, found)


def of(system, site, site_id):
	"""{id: {who, at, what, kind}} of one environment ("main" for the main site)"""
	found = read_json(path(system, site))
	found = found.get(site_id) if isinstance(found, dict) else None
	return found if isinstance(found, dict) else {}


def record(system, site, site_id, items, now=None):
	"""What the package told: [{id, kind, what, who, file}], the newest last. How many were taken"""
	at = int(now if now is not None else time.time())
	taken = {}
	for item in items if isinstance(items, list) else []:
		if not isinstance(item, dict) or not all(isinstance(item.get(key), str) for key in ("id", "kind", "what", "who")):
			continue
		key = item["id"].lower()
		who = "".join(ch for ch in item["who"] if ch.isprintable()).strip()[:80]
		if not who or not ID.fullmatch(key) or item["kind"] not in KINDS or item["what"] not in WHATS:
			continue
		entry = {"who": who, "at": at, "what": item["what"], "kind": item["kind"]}
		taken[key] = entry
		file = item.get("file")
		if isinstance(file, str) and MEDIA_FILE.fullmatch(file) and ".." not in file.split("/"):
			taken[f"file:wwwroot{file}"] = entry
	if taken:
		with _changing(system, site) as found:
			mine = {**(found.get(site_id) if isinstance(found.get(site_id), dict) else {}), **taken}
			if len(mine) > KEEP:
				mine = dict(sorted(mine.items(), key=lambda entry: entry[1].get("at", 0))[-KEEP:])
			found[site_id] = mine
	return len(taken)


def file_id(name, data):
	"""The id of the item a file of a site is: a uSync file's by its first lines (data, bytes), a media file's by its
	path; "" for any other"""
	if name.startswith("wwwroot/media/"):
		return "file:" + name
	if not name.startswith("uSync/") or not data:
		return ""
	root = ROOT.search(data[:2000].decode("utf-8-sig", "replace"))
	if not root:
		return ""
	if "/Languages/" in name and root.group(3):
		return "language:" + root.group(3).lower()
	return root.group(2).lower()


def _ids(source, kinds):
	"""The ids of the items in a site's uSync folders of these kinds, and of its media files"""
	from harbor.environments.sync import synced_paths
	found = set()
	for folder in synced_paths(source, ",".join(kind for kind in kinds if kind != "settings"))[0]:
		for top, _folders, names in os.walk(Path(source, folder)):
			for name in names:
				full = Path(top, name)
				relative = full.relative_to(source).as_posix()
				try:
					if relative.startswith("uSync/"):
						with open(full, "rb") as stream:
							found.add(file_id(relative, stream.read(2000)))
					else:
						found.add(file_id(relative, b""))
				except OSError:
					continue
	found.discard("")
	return found


def synced(system, site, source_id, destination, kinds, source):
	"""After a sync: the destination's items are the source's (its files in the folder source), by whom they were there.
	Settings are mirrored, so all of them; data is merged, so those the source has"""
	with _changing(system, site) as found:
		theirs = found.get(source_id) if isinstance(found.get(source_id), dict) else {}
		mine = found.get(destination) if isinstance(found.get(destination), dict) else {}
		if not theirs and not mine:
			return
		if "settings" in kinds:
			mine = {key: entry for key, entry in mine.items() if entry.get("kind") != "settings"}
			mine.update({key: entry for key, entry in theirs.items() if entry.get("kind") == "settings"})
		else:
			for key in _ids(source, kinds):
				mine.pop(key, None)
				if key in theirs:
					mine[key] = theirs[key]
		found[destination] = mine


def by(system, site, source_id, files):
	"""compare.differences' files, each with who last changed it at the source, as What differs shows them and a sync keeps
	them: Umbraco's items as the package told them, the code's files as the source's history has them (only of a source
	here, with Changes on). What cannot be read is only not said"""
	from harbor.environments import history
	changed = {}
	try:
		folder = history.local_folder(system, site, source_id)
		code = [item["path"] for item in files if not item["id"]]
		if folder and code:
			site_history = _site_history()
			if site_history.tracked(site.name, source_id):
				changed = site_history.last_changes(str(system.path(folder)), code)
	except (OSError, subprocess.SubprocessError, ImportError) as error:
		system.say(f"Who changed the files of {site.name} could not be read: {error}")
	return told(files, of(system, site.name, source_id), changed)


def _site_history():
	"""lib/site_history.py: the admin has it already, a sync on its own (the CLI) not"""
	if str(LIB) not in sys.path:
		sys.path.insert(0, str(LIB))
	import site_history
	return site_history


def told(files, items, history):
	"""compare.differences' files, each with who last changed it at the source (by: {who, at, what}) where that is known:
	an item of Umbraco's from items (of), any other file from its folder's history ({path: {who, at, what}})"""
	for item in files:
		key = item.pop("id", "")
		item.pop("was", None)
		by = items.get(key) if key else history.get(item["path"])
		if by:
			item["by"] = {name: by.get(name) for name in ("who", "at", "what")}
	return files
