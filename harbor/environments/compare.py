"""What a sync would change on its destination, file by file: the source's files compared with the destination's as
they are now, with rsync's own dry run of the sync. Settings: the same folders, mirrored with --delete, and the same
files, by their contents. Data (content, media): merged, so only what it adds or updates; uSync's files by their
contents, the media files by size and time as the sync sends them (they are never rewritten, and reading every picture
would take long). The Sync dialog lists them before a sync, and each file is shown beside the destination's (as Changes
shows a file's versions).

It also tells the sync status what is true: the source's fingerprint differs from the one sent with its last sync after
anything that changed its files, also when the same change reached the destination another way (a publish, an Umbraco
upgrade on both). Where both are the same, nothing waits to be synced.

A Windows destination or source is not compared (its share is reached with rclone, file by file): Unknown is raised.
"""
from contextlib import contextmanager, nullcontext
import base64
import hashlib
from pathlib import Path
import re
import shlex
import shutil
import tempfile
import xml.etree.ElementTree as ElementTree

from harbor.core.system import CommandFailed, Stop
from harbor.environments import saved, settings
from harbor.environments.sync import CODE_FOLDERS, SETTINGS_FOLDERS, Failed, Sync, synced_paths

# What each uSync folder holds, as the list names it
KINDS = {"ContentTypes": "Document type", "DataTypes": "Data type", "Languages": "Language", "MediaTypes": "Media type",
		 "MemberTypes": "Member type", "RelationTypes": "Relation type", "Templates": "Template",
		 "Content": "Content", "Dictionary": "Dictionary item", "Media": "Media"}
DATA = ("content", "media")
USYNC_CONFIG = re.compile(r"uSync/(v[0-9]+|Root)/usync\.config")
# A file shown side by side: larger ones are said to be too large
MAX_SHOWN = 2 * 1024 * 1024
# Changed files read to see whether only their line endings differ: beyond these, the rest are listed as they are
MAX_READ = 300
# A path a sync takes, and nothing else: uSync's folders and usync.config, the code folders and the media files
SYNCED = re.compile(r"uSync/(v[0-9]+|Root)/((%s|Content|Dictionary|Media)/[^\0]+|usync\.config)|(%s|wwwroot/media)/[^\0]+" % (
	"|".join(SETTINGS_FOLDERS), "|".join(re.escape(folder) for folder in CODE_FOLDERS)))


class Unknown(Exception):
	"""The two cannot be compared: a Windows site, a server that did not answer"""


def _where(system, site, site_id):
	"""("local", folder) for files on this server, ("ssh", environment) for an environment on another server"""
	if site_id == "main":
		return "local", Sync(system, site, "", False).main_folder()
	try:
		environment = settings.load(system, site.site_root, site_id)
	except settings.SettingsError as error:
		raise Unknown(str(error)) from None
	if environment.windows:
		raise Unknown("A site on Windows is not compared: its files are on a share")
	if environment.LOCAL_PATH:
		return "local", environment.root
	return "ssh", environment


@contextmanager
def _source(system, site, source_id, data="", pull=True):
	"""The source's files in a folder here: its own, or (an environment on another server) copied here as a sync does"""
	kind, where = _where(system, site, source_id)
	if kind == "local":
		yield str(system.path(where))
		return
	if not pull:
		raise Unknown("The source's files are on another server")
	work = tempfile.mkdtemp()
	try:
		try:
			Sync(system, site, data, False).pull(source_id, work)
		except (CommandFailed, Failed, Stop) as error:
			raise Unknown(f"Its files could not be read: {error}") from None
		yield work
	finally:
		shutil.rmtree(work, ignore_errors=True)


def _changes(output):
	"""rsync's itemized lines (%i %n) as files: new, changed or deleted on the destination. A folder, and a file whose
	contents are the same (its time or owner differs), is no change."""
	found = []
	for line in output.splitlines():
		code, name = line[:11].strip(), line[12:]
		if not name or name.endswith("/"):
			continue
		if code == "*deleting":
			state = "deleted"
		elif len(code) == 11 and code[0] in "<>" and code[1] == "f":
			state = "added" if set(code[2:]) == {"+"} else "changed"
		else:
			continue
		found.append({"path": name, "state": state})
	return found


def _root_name(root):
	"""A uSync item's name in its XML; a page or a media item by where it is (/Home/About), as the tree in Umbraco has it"""
	return (root.findtext("Info/Path") or root.findtext("Info/Name") or root.findtext("Name") or root.get("Alias") or "").strip()


def _xml_name(data):
	"""The name in a uSync file's bytes, "" when it cannot be read"""
	if not data:
		return ""
	try:
		return _root_name(ElementTree.fromstring(data.decode("utf-8-sig")))
	except (UnicodeDecodeError, ElementTree.ParseError):
		return ""


def _name(source, path, read=True):
	"""A uSync file by what it is (Data type, Richtext editor), from its XML at the source (read=False: one deleted
	there, by its kind alone); ("", "") for any other file"""
	parts = path.split("/")
	if len(parts) < 4 or parts[0] != "uSync" or parts[2] not in KINDS:
		return "", ""
	if not read:
		return KINDS[parts[2]], ""
	try:
		root = ElementTree.parse(Path(source, path)).getroot()
	except (OSError, ElementTree.ParseError):
		return KINDS[parts[2]], ""
	name = _root_name(root)
	kind = KINDS[parts[2]]
	if parts[2] == "ContentTypes" and (root.findtext("Info/IsElement") or "").lower() == "true":
		kind = "Element type"
	return kind, name


# What a file is, by a key the lists group it by (and Umbraco says in its user's language): a uSync file by its kind,
# any other by where it is, as Umbraco's Settings has them
TYPES = {"Document type": "documentType", "Element type": "elementType", "Data type": "dataType", "Language": "language",
		 "Media type": "mediaType", "Member type": "memberType", "Relation type": "relationType", "Template": "template",
		 "Content": "content", "Dictionary item": "dictionary", "Media": "media"}
FOLDERS = ((re.compile(r"Views/[^/]+\.cshtml"), "template"), (re.compile(r"Views/Partials/.+"), "partialView"), (re.compile(r"Views/.+"), "view"),
		   (re.compile(r"wwwroot/scripts/.+"), "script"), (re.compile(r"wwwroot/css/.+"), "stylesheet"), (re.compile(r"wwwroot/media/.+"), "mediaFile"))


def _type(path, kind):
	"""The key of what a file is (documentType, template, script …), "other" for one of none of them"""
	if kind:
		return TYPES.get(kind, "other")
	return next((key for pattern, key in FOLDERS if pattern.fullmatch(path)), "other")


def differences(system, site, source_id, destination, data="", pull=True, folder=""):
	"""What a sync from source_id would change on destination, sorted by path: [{path, state, kind, name, type}], state
	added, changed or deleted there, and the id of the item
	it is in Umbraco and what the destination has of it (was, for print_of); saved.told takes both out. data: "" for settings, else the kinds merged (content, media, or both, by commas).
	pull=False: Unknown for a source on another server (it is not copied here for a status). folder: the
	source's files, where a sync has them here already."""
	if source_id == destination:
		raise Unknown("The source and destination are the same")
	if data and not set(data.split(",")) <= set(DATA):
		raise Unknown("Data is content, media or both")
	kind, where = _where(system, site, destination)
	with nullcontext(folder) if folder else _source(system, site, source_id, data, pull) as source:
		mirror, files = synced_paths(source, data)
		if not mirror:
			return []
		# Settings: each mirrored folder with --delete inside it, the files on their own, and nothing else (an excluded
		# file is never deleted), as the sync sends them one by one. Data: merged, nothing deleted; the media files by
		# size and time, as the sync sends them, and the rest by contents
		media = [path for path in mirror if path == "wwwroot/media"]
		groups = [([path for path in mirror if path not in media], files, ["--checksum"]), (media, [], [])]
		found = []
		for folders, single, how in groups:
			if not folders and not single:
				continue
			check = ["-a", *how, "--dry-run", *([] if data else ["--delete"]), "--out-format=%i %n", *_filters(folders, single)]
			if kind == "local":
				found += _run(system, ["rsync", *check, f"{source}/", f"{system.path(where)}/"])
			else:
				ssh, env, sudo = Sync.ssh(where)
				found += _run(system, ["rsync", "-e", " ".join(ssh), f"--rsync-path={sudo + ' ' if sudo else ''}rsync", *check,
									   f"{source}/", f"{where.USER}@{where.IP}:{where.root}/"], env)
		# uSync's own usync.config is sent, never listed: it says how uSync works, nothing anyone made on the site, and
		# it is rewritten by an upgrade of uSync. What it is not counted for either: a status says nothing about it
		found = [item for item in found if not USYNC_CONFIG.fullmatch(item["path"])]
		# A text whose lines are the same is no difference: only its line endings (CRLF), a BOM or its last line break
		# differ, which an editor or a build changes and the diff does not show
		changed = [item["path"] for item in found if item["state"] == "changed" and not item["path"].startswith("wwwroot/media/")][:MAX_READ]
		theirs = {}
		if changed:
			theirs = _texts(system, kind, where, changed)
			same = {path for path in changed if theirs.get(path) is not None and _lines(theirs[path]) == _lines(_local(Path(source, path)))}
			found = [item for item in found if item["path"] not in same]
		for item in found:
			item["kind"], item["name"] = _name(source, item["path"], item["state"] != "deleted")
			item["type"] = _type(item["path"], item["kind"])
			item["id"] = saved.file_id(item["path"], _head(Path(source, item["path"])) if item["state"] != "deleted" else b"")
		# One deleted there by its name there (it is not here to read)
		gone = [item for item in found if item["state"] == "deleted"][:MAX_READ]
		if gone:
			texts = _texts(system, kind, where, [item["path"] for item in gone])
			theirs.update(texts)
			for item in gone:
				if item["kind"]:
					item["name"] = _xml_name(texts.get(item["path"]))
					item["id"] = saved.file_id(item["path"], texts.get(item["path"]))
		for item in found:
			item["was"] = _was(item, theirs.get(item["path"]))
		return sorted(found, key=lambda item: item["path"])


def _was(item, data):
	"""What the destination has of a file that differs, as a value to compare with another destination's: "new" for none,
	"media" for a media file (told by its name, size and time, never read), "" when it is not known"""
	if item["state"] == "added":
		return "new"
	if item["path"].startswith("wwwroot/media/"):
		return "media"
	if data is None:
		return ""
	lines = _lines(data)
	return hashlib.sha256(data if lines is None else lines.encode()).hexdigest()


def print_of(files):
	"""differences' files in one value: two destinations with the same differ in the same files, which hold the same there,
	so one What differs tells of both. "" when there are none, or when what one holds is not known"""
	if not files or not all(item["was"] for item in files):
		return ""
	return hashlib.sha256("\n".join(f"{item['path']}\0{item['state']}\0{item['was']}" for item in files).encode()).hexdigest()


def _head(full):
	"""The first lines of a file here, b"" when it cannot be read"""
	try:
		with open(full, "rb") as stream:
			return stream.read(2000)
	except OSError:
		return b""


def _lines(data):
	"""A text's lines as a diff compares them: without a BOM, CRLF as LF, without its last line breaks; None for a file
	that is not text (or not there), which is never the same as another"""
	if data is None:
		return None
	try:
		text = data.decode("utf-8-sig")
	except UnicodeDecodeError:
		return None
	return text.replace("\r\n", "\n").rstrip("\n")


def _local(full):
	"""A file here, as _texts reads one: its bytes, or None when it is not there or too large"""
	try:
		return full.read_bytes() if full.is_file() and full.stat().st_size <= MAX_SHOWN else None
	except OSError:
		return None


def _texts(system, kind, where, paths):
	"""Several files of a site at once, by their paths in it: {path: bytes}, None for one not there or too large. Over
	SSH in one call (a status reads them too)"""
	if kind == "local":
		return {path: _local(system.path(f"{where}/{path}")) for path in paths}
	root = shlex.quote(where.root)
	script = (f'cd {root} || exit 3; for f in "$@"; do if [ -f "$f" ] && [ "$(stat -c %s "$f")" -le {MAX_SHOWN} ]; then '
			  'printf "%s\t" "$f"; base64 -w0 "$f"; echo; fi; done')
	result = settings.remote_exec(system, where, f"bash -c {shlex.quote(script)} _ {' '.join(shlex.quote(path) for path in paths)}",
								  check=False, capture=True)
	found = dict.fromkeys(paths)
	if not result.ok:
		return found
	for line in result.stdout.splitlines():
		path, _, data = line.partition("\t")
		if path in found:
			try:
				found[path] = base64.b64decode(data)
			except ValueError:
				continue
	return found


def _filters(mirror, files):
	"""rsync's rules for what a sync takes: the folders above each (not their other files), each mirrored folder whole,
	each file alone, and nothing else"""
	rules, above = [], []
	for path in [*mirror, *files]:
		parts = path.split("/")
		above += ["/" + "/".join(parts[:depth]) + "/" for depth in range(1, len(parts))]
	rules += [f"--include={folder}" for folder in dict.fromkeys(above)]
	rules += [f"--include=/{path}/***" for path in mirror] + [f"--include=/{path}" for path in files]
	return [*rules, "--exclude=*"]


def _run(system, argv, env=None):
	result = system.run(*argv, env=env, check=False, capture=True)
	if not result.ok:
		said = (result.stderr or result.stdout).strip()
		raise Unknown(said.splitlines()[-1] if said else "rsync could not compare them")
	return _changes(result.stdout)


def differs(system, site, source_id, destination, kind="settings"):
	"""How many files a sync of this kind (settings, content or media) would change on destination, 0 when none, and their
	print (print_of); (None, "") when that cannot be told cheaply (a source on another server, a Windows site, a server that did not answer)"""
	try:
		files = differences(system, site, source_id, destination, "" if kind == "settings" else kind, pull=False)
		return len(files), print_of(files)
	except (Unknown, CommandFailed, Stop, OSError):
		return None, ""


def _read(system, site, site_id, path):
	"""A file a sync takes, as it is on that site: its bytes, or None when it is not there"""
	kind, where = _where(system, site, site_id)
	if kind == "local":
		full = system.path(f"{where}/{path}")
		if not full.is_file():
			return None
		if full.stat().st_size > MAX_SHOWN:
			raise Unknown("The file is too large to show")
		return full.read_bytes()
	full = shlex.quote(f"{where.root}/{path}")
	result = settings.remote_exec(system, where, f"bash -c {shlex.quote(f'test -f {full} || exit 3; [ $(stat -c %s {full}) -le {MAX_SHOWN} ] || exit 4; base64 -w0 {full}')}",
								  check=False, capture=True)
	if result.returncode == 3:
		return None
	if result.returncode == 4:
		raise Unknown("The file is too large to show")
	if not result.ok:
		raise Unknown((result.stderr or "").strip() or "Its server did not answer")
	return base64.b64decode(result.stdout.strip() or b"")


def pair(system, site, source_id, destination, path):
	"""One file a sync would change, as the destination has it (before) and as the source has it (after): text, None
	where it is not there, or binary: True for a file that is not text"""
	path = path.strip().lstrip("/")
	if ".." in path.split("/") or not SYNCED.fullmatch(path):
		raise Unknown("Only a file a sync takes is shown")
	before, after = _read(system, site, destination, path), _read(system, site, source_id, path)
	try:
		return {"before": before.decode("utf-8-sig") if before is not None else None,
				"after": after.decode("utf-8-sig") if after is not None else None, "binary": False}
	except UnicodeDecodeError:
		return {"before": None, "after": None, "binary": True}
